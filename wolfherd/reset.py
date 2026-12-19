"""Clear definitions only in the named AgentTools session."""

import re
import sys

from .status import check_endpoint


def reset(url: str, session: str) -> int:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,63}", session):
        print("invalid session ID", file=sys.stderr)
        return 2
    result = check_endpoint(url, action="reset", target=session)
    print(result.detail, file=sys.stdout if result.ok else sys.stderr)
    return 0 if result.ok else 1
