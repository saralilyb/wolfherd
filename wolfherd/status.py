"""Authenticated readiness and calculation checks against the running service."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from .auth import CredentialError, bearer
from .config import is_loopback, load_config
from .endpoint import socket_settings
from .serve import proxy_environment

ERRORS = {
    2: "endpoint did not reject anonymous or invalid credentials with HTTP 401",
    3: "authentication rejected",
    4: "WolframLanguageEvaluator unavailable",
    5: "native session support missing; update Wolfram/AgentTools",
    6: "wrong result or evaluation error",
    7: "reset refused; could not verify the existing session and its context",
    8: "connection failed",
    9: "probe timed out; the kernel may be busy",
    10: "MCP protocol or transport failure",
    11: "cannot verify the local listener owner",
    12: "reset incomplete or unverified; protected symbols may remain",
}
SUCCESS = {
    "ready": "authenticated evaluator ready; native sessions supported",
    "smoke": "running evaluator returned Prime[1000] = 7919",
    "reset": "selected session's top-level symbols cleared",
}


@dataclass(frozen=True)
class EndpointStatus:
    url: str
    ok: bool
    detail: str
    transport: str = "tcp"

    def as_json(self) -> str:
        return json.dumps(asdict(self), indent=2)


def check_endpoint(
    url: str, timeout: int = 40, *, action: str = "ready", target: str = ""
) -> EndpointStatus:
    config = load_config()
    if not is_loopback(config.host) or url != config.url:
        return EndpointStatus("", False, "probes require the configured loopback URL")
    if action not in SUCCESS:
        raise ValueError("unknown probe")
    try:
        endpoint = socket_settings()
    except (ValueError, OSError):
        return EndpointStatus(url, False, "invalid Unix socket configuration", "unix")
    mode = "unix" if endpoint else "tcp"
    worker = Path(__file__).with_name("_probe.py").resolve()
    try:
        request = {
            "url": url,
            "token": bearer(),
            "action": action,
            "target": target,
            "socket_path": str(endpoint.path) if endpoint else None,
        }
        env = os.environ.copy()
        env.pop("MCP_PROXY_AUTH_TOKEN", None)
        result = subprocess.run(
            [*proxy_environment(), "python", "-I", "-B", str(worker)],
            input=json.dumps(request),
            text=True,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except CredentialError as exc:
        return EndpointStatus(url, False, str(exc), mode)
    except subprocess.TimeoutExpired:
        return EndpointStatus(url, False, ERRORS[9], mode)
    except OSError:
        return EndpointStatus(url, False, "cannot start uvx probe", mode)
    marker = re.fullmatch(r"wolfherd-probe:(\d{1,2})\n?", result.stdout)
    if result.returncode or not marker:
        return EndpointStatus(url, False, "probe could not run", mode)
    code = int(marker[1])
    if code:
        return EndpointStatus(url, False, ERRORS.get(code, "unknown probe error"), mode)
    return EndpointStatus(url, True, SUCCESS[action], mode)


def status_json() -> str:
    return check_endpoint(load_config().url).as_json()
