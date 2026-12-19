"""Run pinned mcp-proxy over one private, pre-bound Unix socket."""

import fcntl
import os
import socket
import sys
from functools import partial
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace

import uvicorn
from mcp_proxy import mcp_server
from mcp_proxy.__main__ import main


def serve(path: Path, gid: int) -> None:
    if version("mcp-proxy") != "0.15.2" or version("uvicorn") != "0.58.0":
        raise RuntimeError("unsupported Unix socket adapter versions")
    if not os.environ.get("MCP_PROXY_AUTH_TOKEN"):
        raise RuntimeError("no bearer configured")
    # Hold a directory lock until exit. Only remove a stale, owned socket
    # after verifying that it is no longer accepting connections.
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if (
        path.is_socket()
        and not path.is_symlink()
        and path.stat().st_uid == os.geteuid()
    ):
        with socket.socket(socket.AF_UNIX) as check:
            check.settimeout(1)
            try:
                check.connect(str(path))
            except ConnectionRefusedError:
                path.unlink()
            else:
                raise RuntimeError("another server owns the socket")

    os.umask(0o077)
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        if gid >= 0 and path.stat().st_gid != gid:
            raise RuntimeError("Unix socket did not inherit the dedicated group")
        path.chmod(0o660 if gid >= 0 else 0o600)
        # 0.15.2 exposes neither --uds nor --fd. Supply Uvicorn's public fd
        # option only to this worker's mcp_server module. Never patch Uvicorn
        # globally. Recheck this adapter on any proxy or Uvicorn upgrade.
        mcp_server.uvicorn = SimpleNamespace(
            Config=partial(uvicorn.Config, fd=listener.fileno()),
            Server=uvicorn.Server,
        )
        main()


if __name__ == "__main__":
    serve(Path(sys.argv.pop(1)), int(sys.argv.pop(1)))
