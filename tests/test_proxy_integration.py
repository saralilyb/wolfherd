"""Optional real loopback integration. Uses uvx's existing MCP SDK, no Wolfram license."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-B", "-m", "wolfherd.cli"]


def backend():
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("fixture")
    assert "MCP_PROXY_AUTH_TOKEN" not in os.environ

    @server.tool()
    def WolframLanguageEvaluator(code: str, session: str = ""):
        if session:
            assert f"Sessions`{session}`" in code and "Global" not in code
            assert ("Remove" not in code) or f"Sessions`{session}`*" in code
            from mcp.types import TextContent

            return [
                TextContent(type="text", text="Out[2]= True"),
                TextContent(
                    type="text",
                    text=f'<system-reminder>Pass session="{session}" in future calls to this tool to continue this session.</system-reminder>',
                ),
            ]
        assert code == "Prime[1000]"
        return "Out[1]= 7919"

    server.run()


@unittest.skipUnless(
    os.name == "posix"
    and (__name__ == "__main__" or os.environ.get("WOLFHERD_INTEGRATION") == "1"),
    "Run in the locked proxy environment with WOLFHERD_INTEGRATION=1",
)
class ProxyIntegration(unittest.TestCase):
    def test_tcp(self):
        self.run_proxy(False)

    def test_unix(self):
        self.run_proxy(True)

    def run_proxy(self, unix):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            home = str(Path(tmp).resolve())
            endpoint = home + "/test.sock"
            path = Path(home) / "backend"
            path.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" -I -B "{__file__}" backend\n'
            )
            path.chmod(0o700)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            env = dict(
                os.environ,
                WOLFHERD_PORT=str(port),
                WOLFHERD_HOST="127.0.0.1",
                WOLFRAM_BIN=str(path),
                WOLFHERD_TOKEN_FILE=home + "/token",
            )
            env.pop("MCP_PROXY_AUTH_TOKEN", None)
            env["HOME"] = home
            env.setdefault("UV_CACHE_DIR", str(Path.home() / ".cache/uv"))
            env["UV_OFFLINE"] = "1"
            env["UV_PYTHON"] = sys.executable
            if unix:
                env["WOLFHERD_SOCKET"] = endpoint
            else:
                env.pop("WOLFHERD_SOCKET", None)

            def run(*args, **overrides):
                return subprocess.run(
                    CLI + list(args),
                    cwd=ROOT,
                    env={**env, **overrides},
                    capture_output=True,
                    timeout=50,
                    text=True,
                    check=False,
                )

            self.assertEqual(run("init-token").returncode, 0)
            self.assertNotEqual(run("status").returncode, 0)
            if unix:
                # Real stale inode left by an unclean exit.
                with socket.socket(socket.AF_UNIX) as stale:
                    stale.bind(endpoint)
            proc = subprocess.Popen(
                CLI + ["serve"],
                cwd=ROOT,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                for _ in range(100):
                    self.assertIsNone(proc.poll())
                    with socket.socket(
                        socket.AF_UNIX if unix else socket.AF_INET
                    ) as sock:
                        if not sock.connect_ex(
                            endpoint if unix else ("127.0.0.1", port)
                        ):
                            break
                    time.sleep(0.1)
                else:
                    self.fail("proxy did not start")
                if unix:
                    with socket.socket() as sock:
                        self.assertNotEqual(sock.connect_ex(("127.0.0.1", port)), 0)
                    self.assertEqual(os.stat(endpoint).st_mode & 0o777, 0o600)
                    original = os.stat(endpoint).st_ino
                    duplicate = run("serve")
                    self.assertNotEqual(duplicate.returncode, 0)
                    self.assertEqual(os.stat(endpoint).st_ino, original)
                for args in (
                    ["status"],
                    ["doctor", "--wolfram-smoke"],
                    ["reset", "--session", "Probe"],
                ):
                    result = run(*args)
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                bad = run("status", MCP_PROXY_AUTH_TOKEN=secrets.token_hex(32))
                self.assertNotEqual(bad.returncode, 0)
                self.assertIn("authentication rejected", bad.stdout)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


if __name__ == "__main__":
    if sys.argv[1:] == ["backend"]:
        backend()
    else:
        unittest.main()
