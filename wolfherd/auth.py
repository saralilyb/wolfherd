"""Read a service bearer without putting it in argv, logs or configuration."""

from __future__ import annotations

import os
import re
import secrets
import stat
import tempfile
from pathlib import Path


class CredentialError(ValueError):
    pass


def socket_token_path() -> Path:
    return Path.home() / ".config/wolfherd/socket-token"


def token_path() -> Path:
    if "WOLFHERD_TOKEN_FILE" in os.environ:
        return Path(os.environ["WOLFHERD_TOKEN_FILE"])
    private = socket_token_path()
    if os.path.lexists(private) or os.path.lexists(private.with_name("socket.conf")):
        return private
    return private.with_name("token")


def init_token() -> None:
    """Create a private local credential exactly once. Never print it."""
    path = token_path()
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if os.name == "posix":
        info = path.parent.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o022
        ):
            raise CredentialError("unsafe credential directory")
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="wb", delete=False
    ) as stream:
        temp = Path(stream.name)
        try:
            stream.write((secrets.token_urlsafe(32) + "\n").encode("ascii"))
            stream.flush()
            os.fsync(stream.fileno())
        except OSError:
            stream.close()
            temp.unlink()
            raise
    try:
        os.link(temp, path)  # Atomic create, no replacement or partially written token.
    finally:
        temp.unlink()


def _from_file(path: Path) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise CredentialError("bearer file must be a regular file")
            if os.name == "posix" and (
                info.st_uid != os.geteuid() or info.st_mode & 0o077
            ):
                raise CredentialError(
                    "bearer file must be owned by this user and private"
                )
            return (
                os.read(fd, 1024).decode("ascii").removesuffix("\n").removesuffix("\r")
            )
        finally:
            os.close(fd)
    except (OSError, UnicodeError):
        raise CredentialError(
            "cannot read bearer file; provision it or use init-token"
        ) from None


def bearer() -> str:
    value = os.environ.get("MCP_PROXY_AUTH_TOKEN")
    if value is None:
        value = _from_file(token_path())
    if not re.fullmatch(r"[A-Za-z0-9._~+/-]{32,256}={0,2}", value):
        raise CredentialError("invalid bearer; use a random, single-line token")
    return value
