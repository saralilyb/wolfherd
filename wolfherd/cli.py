"""Command-line interface for wolfherd."""

from __future__ import annotations

import argparse
import re
import sys

from .auth import init_token
from .clients import render_client
from .config import PROXY_VERSION, is_loopback, load_config
from .doctor import doctor
from .endpoint import socket_settings
from .reset import reset
from .serve import serve
from .status import check_endpoint
from .supervisors import install, restart, uninstall

PLATFORMS = ("macos", "linux", "windows")
CLIENTS = ("hermes", "claude", "stdio-shim")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wolfherd",
        description="Run one shared Wolfram MCP kernel for local agents.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("serve", help="run the shared MCP proxy in the foreground")

    sub.add_parser("init-token", help="create a private local bearer file once")

    install_p = sub.add_parser(
        "install",
        help="install the platform supervisor",
    )
    install_p.add_argument("--platform", choices=PLATFORMS)
    install_p.add_argument("--dry-run", action="store_true")

    uninstall_p = sub.add_parser("uninstall", help="remove the supervisor")
    uninstall_p.add_argument("--platform", choices=PLATFORMS)
    uninstall_p.add_argument("--dry-run", action="store_true")

    restart_p = sub.add_parser("restart", help="restart the supervised proxy")
    restart_p.add_argument("--platform", choices=PLATFORMS)
    restart_p.add_argument("--dry-run", action="store_true")

    status_p = sub.add_parser("status", help="check the HTTP MCP endpoint")
    status_p.add_argument("--json", action="store_true")
    status_p.add_argument("--url")

    doctor_p = sub.add_parser("doctor", help="diagnose the local setup")
    doctor_p.add_argument(
        "--wolfram-smoke",
        action="store_true",
        help="evaluate Prime[1000] through the running server",
    )

    client_p = sub.add_parser("client", help="print client config snippets")
    client_p.add_argument("client", choices=CLIENTS)
    client_p.add_argument("--url")
    client_p.add_argument("--name")
    client_p.add_argument("--mcp-proxy-version", default=PROXY_VERSION)

    reset_p = sub.add_parser("reset", help="clear symbols in one native session")
    reset_p.add_argument("--url")
    reset_p.add_argument("--session", required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)

    if args.command == "init-token":
        try:
            init_token()
        except FileExistsError:
            parser.error("token file already exists; refusing to overwrite it")
        except (OSError, ValueError):
            parser.error("cannot create private token file")
        print("private token file created")
        return 0
    try:
        config = load_config()
    except ValueError as exc:
        parser.error(str(exc))
    if args.command == "serve":
        return serve(config)
    if args.command == "install":
        install(args.platform, dry_run=args.dry_run)
        return 0
    if args.command == "uninstall":
        uninstall(args.platform, dry_run=args.dry_run)
        return 0
    if args.command == "restart":
        restart(args.platform, dry_run=args.dry_run)
        return 0
    if args.command == "status":
        status = check_endpoint(args.url or config.url)
        print(status.as_json() if args.json else status.detail)
        return 0 if status.ok else 1
    if args.command == "doctor":
        return doctor(smoke=args.wolfram_smoke)
    if args.command == "client":
        try:
            if socket_settings() is not None:
                parser.error(
                    "this upstream uses a private socket; connect through the broker"
                )
        except (OSError, ValueError):
            parser.error("invalid Unix socket settings")
        if not is_loopback(config.host) or args.url not in (None, config.url):
            parser.error("client templates require the configured loopback URL")
        if args.name and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", args.name):
            parser.error("invalid client name")
        if args.mcp_proxy_version != PROXY_VERSION:
            parser.error("unsupported proxy version")
        print(
            render_client(
                args.client,
                args.url or config.url,
                args.name,
                args.mcp_proxy_version,
            ),
            end="",
        )
        return 0
    if args.command == "reset":
        return reset(args.url or config.url, args.session)

    raise AssertionError(args.command)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
