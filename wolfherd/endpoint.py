"""Connection settings shared by the launcher and its diagnostics."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .auth import socket_token_path


@dataclass(frozen=True)
class UnixEndpoint:
    path: Path
    gid: int | None


def socket_settings() -> UnixEndpoint | None:
    """Use a protected directory. Never downgrade a socket credential to TCP."""
    value = os.environ.get("WOLFHERD_SOCKET")
    group = os.environ.get("WOLFHERD_SOCKET_GROUP")
    if value is None:
        setting = socket_token_path().with_name("socket.conf")
        try:
            lines = setting.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            if setting.is_symlink() or os.path.lexists(socket_token_path()):
                raise ValueError("missing Unix socket configuration") from None
            return None
        if len(lines) not in (1, 2):
            raise ValueError("invalid Unix socket configuration")
        value = lines[0]
        group = lines[1] if len(lines) == 2 else None
    path = Path(value)
    if (
        os.name != "posix"
        or not value.startswith("/")
        or value.startswith("//")
        or ".." in path.parts
        or not path.name
        or str(path) != value
        or "\n" in value
        or "\0" in value
        or len(os.fsencode(path)) > 103
    ):
        raise ValueError("expected a short absolute Unix socket path")

    uid = os.geteuid()
    for folder in reversed(path.parents):
        info = folder.lstat()
        sticky = (
            folder != path.parent and info.st_uid == 0 and info.st_mode & stat.S_ISVTX
        )
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid not in (0, uid)
            or (info.st_mode & 0o022 and not sticky)
        ):
            raise ValueError("unprotected socket directory")
    if info.st_uid != uid or info.st_mode & 0o007:
        raise ValueError("use a private, owner-controlled socket directory")
    gid = None
    if group is not None:
        import grp

        try:
            gid = grp.getgrnam(group).gr_gid
        except KeyError:
            raise ValueError("unknown socket group") from None
        if gid == os.getegid() or gid != info.st_gid or not info.st_mode & 0o010:
            raise ValueError("use a dedicated socket directory group")
    endpoint = UnixEndpoint(path, gid)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return endpoint
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != uid:
        raise ValueError("unexpected Unix socket type or owner")
    if gid is not None and info.st_gid != gid:
        raise ValueError("incorrect socket group")
    return endpoint
