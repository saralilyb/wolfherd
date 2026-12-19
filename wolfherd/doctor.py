"""Diagnostic checks for wolfherd installations."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from .config import (
    detect_platform,
    discover_wsl_interop,
    is_wsl,
    load_config,
    needs_wsl_interop,
)
from .serve import build_command, find_uvx
from .status import check_endpoint


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str

    def render(self) -> str:
        marker = "ok" if self.ok else "fail"
        return f"[{marker}] {self.name}: {self.detail}"


def _exists_or_on_path(command: str) -> bool:
    if Path(command).exists():
        return True
    return shutil.which(command) is not None


def run_checks(smoke: bool = False) -> list[Check]:
    config = load_config()
    checks: list[Check] = []
    platform_name = detect_platform()
    checks.append(Check("platform", True, platform_name))
    checks.append(Check("wsl", True, "yes" if is_wsl() else "no"))
    checks.append(Check("license mode", True, config.license_mode))
    checks.append(Check("state model", True, config.state_model))

    uvx = find_uvx()
    checks.append(Check("uvx", _exists_or_on_path(uvx), uvx))
    wolfram = config.paths.wolfram_bin
    checks.append(Check("wolfram binary", _exists_or_on_path(wolfram), wolfram))
    if needs_wsl_interop(wolfram):
        interop = discover_wsl_interop()
        checks.append(
            Check(
                "wsl interop",
                bool(interop),
                interop or "missing; Windows .exe launch will fail",
            )
        )

    try:
        build_command(config)
    except (OSError, ValueError) as exc:
        checks.append(Check("proxy pin", False, str(exc)))
    else:
        checks.append(Check("proxy pin", True, config.mcp_proxy_version))

    endpoint = check_endpoint(config.url, action="smoke" if smoke else "ready")
    checks.append(Check("live evaluator", endpoint.ok, endpoint.detail))
    return checks


def render_doctor(smoke: bool = False) -> str:
    return "\n".join(check.render() for check in run_checks(smoke)) + "\n"


def doctor(smoke: bool = False) -> int:
    checks = run_checks(smoke)
    for check in checks:
        print(check.render())
    return 0 if all(check.ok for check in checks) else 1
