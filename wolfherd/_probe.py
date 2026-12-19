"""Isolated MCP worker. Private input via stdin, one fixed status on stdout."""

import asyncio
import json
import logging
import os
import re
import secrets
import subprocess
import sys

EVALUATOR = "WolframLanguageEvaluator"


def exact_result(result, expected, session=None):
    """Match one result block and only the optional AgentTools session notice."""
    if result.isError or len(result.content) not in (1, 2):
        return False
    output = getattr(result.content[0], "text", "").strip()
    if not re.fullmatch(r"(?:Out\[\d+\]=\s*)?" + re.escape(expected), output):
        return False
    if len(result.content) == 1:
        return session is None
    note = getattr(result.content[1], "text", "").strip()
    restored = (
        "The kernel process for this session has changed (e.g. the server restarted), "
        "so the session was restored from its last saved state. Session definitions "
        "and history were restored, but other kernel state (e.g. packages loaded with "
        "Get or Needs) may be missing and might need to be reloaded. "
    )
    match = re.fullmatch(
        r"<system-reminder>(?:" + re.escape(restored) + r")?"
        r'Pass session="([a-zA-Z][a-zA-Z0-9]{0,63})" '
        r"in future calls to this tool to continue this session\.</system-reminder>",
        note,
    )
    if not match:
        return False
    return session is None or match[1] == session


async def exercise(session, action, target):
    tools = (await session.list_tools()).tools
    matches = [tool for tool in tools if tool.name == EVALUATOR]
    if len(matches) != 1:
        return 4
    properties = matches[0].inputSchema.get("properties", {})
    if not {"code", "session"} <= properties.keys():
        return 5
    if action == "ready":
        return 0
    if action == "smoke":
        result = await session.call_tool(EVALUATOR, {"code": "Prime[1000]"})
        return 0 if exact_result(result, "7919") else 6
    if action != "reset" or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,63}", target):
        return 7

    # An unknown ID starts an empty session. Check the returned ID and
    # AgentTools' restore notice before sending anything destructive.
    context = f"Sessions`{target}`"
    guard = f'System`SameQ[System`$Context,"{context}"]'
    resumed = await session.call_tool(EVALUATOR, {"session": target, "code": guard})
    if not exact_result(resumed, "True", target):
        return 7
    # Repeat the guard in the operation itself. Never unprotect symbols,
    # remove history or touch Global / other contexts on a failed resume.
    code = (
        f'System`If[{guard},System`Quiet[System`Remove["{context}*"]];'
        f'System`SameQ[System`Names["{context}*"],{{}}],System`False]'
    )
    result = await session.call_tool(EVALUATOR, {"session": target, "code": code})
    return 0 if exact_result(result, "True", target) else 12


class UnexpectedOwner(Exception):
    pass


async def verify_tcp_owner(event, info):
    """On macOS, check the accepted peer of this connection before any writes."""
    if event != "connection.connect_tcp.complete":
        return
    stream = info["return_value"]
    client = stream.get_extra_info("client_addr")
    server = stream.get_extra_info("server_addr")
    if not client or not server:
        raise UnexpectedOwner

    def addr(pair):
        host, port = pair[:2]
        return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"

    # lsof sees this user's sockets. Select the server half, never our own.
    pair = f"n{addr(server)}->{addr(client)}"
    for _ in range(3):
        result = await asyncio.to_thread(
            subprocess.run,
            [
                "/usr/sbin/lsof",
                "-nP",
                "-a",
                "-u",
                str(os.geteuid()),
                f"-iTCP:{server[1]}",
                "-sTCP:ESTABLISHED",
                "-Fn",
            ],
            text=True,
            capture_output=True,
            timeout=3,
            check=False,
        )
        if result.returncode == 0 and pair in result.stdout.splitlines():
            return
        await asyncio.sleep(0.05)
    raise UnexpectedOwner


async def guard_request(request):
    request.extensions["trace"] = verify_tcp_owner


async def rejects_unauthorized(client, url):
    for method, path in (
        ("GET", "/mcp"),
        ("POST", "/mcp"),
        ("GET", "/sse"),
        ("POST", "/messages/"),
        ("GET", "/status"),
    ):
        async with client.stream(method, url.removesuffix("/mcp") + path) as response:
            if response.status_code != 401:
                return False
    wrong = {"Authorization": "Bearer " + secrets.token_urlsafe(32)}
    async with client.stream("POST", url, headers=wrong) as response:
        return response.status_code == 401


async def probe(url, token, action, target, socket_path=None):
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    hooks = {}
    if socket_path is None and sys.platform == "darwin":
        hooks["request"] = [guard_request]
    transport = httpx.AsyncHTTPTransport(uds=socket_path, trust_env=False)
    async with httpx.AsyncClient(
        transport=transport,
        trust_env=False,
        follow_redirects=False,
        event_hooks=hooks,
        timeout=httpx.Timeout(10, read=30),
    ) as client:
        if not await rejects_unauthorized(client, url):
            return 2
        client.headers["Authorization"] = "Bearer " + token
        async with (
            streamable_http_client(url, http_client=client) as (
                reader,
                writer,
                _,
            ),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            return await exercise(session, action, target)


def classify(exc):
    import httpx

    if isinstance(exc, BaseExceptionGroup):
        codes = {classify(e) for e in exc.exceptions}
        return next((code for code in (11, 3, 8, 9) if code in codes), 10)
    if isinstance(exc, UnexpectedOwner):
        return 11
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (
        401,
        403,
    ):
        return 3
    if isinstance(exc, httpx.ConnectError):
        return 8
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return 9
    return 10


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        status = asyncio.run(asyncio.wait_for(probe(**json.load(sys.stdin)), 30))
    except Exception as exc:  # noqa: BLE001 - never print credential-bearing exceptions
        status = classify(exc)
    print(f"wolfherd-probe:{status}")
