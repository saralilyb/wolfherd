"""Socket settings are independent of the operator's active login service."""

import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wolfherd import auth, endpoint, serve
from wolfherd.config import load_config


@unittest.skipUnless(os.name == "posix", "Unix sockets")
class EndpointTests(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(private.cleanup)
        self.root = Path(private.name).resolve()
        self.sock = self.root / "mcp.sock"
        private_env = patch.dict(os.environ, HOME=str(self.root))
        private_env.start()
        self.addCleanup(private_env.stop)
        for key in (
            "WOLFHERD_SOCKET",
            "WOLFHERD_SOCKET_GROUP",
            "WOLFHERD_TOKEN_FILE",
            "MCP_PROXY_AUTH_TOKEN",
        ):
            os.environ.pop(key, None)

    def test_socket_token_never_falls_back_to_tcp(self):
        self.assertIsNone(endpoint.socket_settings())
        marker = auth.socket_token_path().with_name("socket.conf")
        marker.parent.mkdir(mode=0o700, parents=True)
        marker.write_text(str(self.sock) + "\n")
        auth.init_token()
        self.assertTrue(auth.socket_token_path().is_file())
        command = serve.build_command(load_config())
        self.assertIn(str(self.sock), command)
        self.assertIn("_unix.py", str(command))
        marker.unlink()
        with self.assertRaises(ValueError):
            serve.build_command(load_config())

    def test_invalid_paths(self):
        for path in ("", "relative.sock", "/tmp/../mcp.sock", "/" + "A" * 105):
            with (
                patch.dict(os.environ, WOLFHERD_SOCKET=path),
                self.assertRaises(ValueError),
            ):
                endpoint.socket_settings()
        self.sock.write_text("unrelated")
        with (
            patch.dict(os.environ, WOLFHERD_SOCKET=str(self.sock)),
            self.assertRaises(ValueError),
        ):
            endpoint.socket_settings()
        link = self.root / "link"
        link.symlink_to(self.root)
        with (
            patch.dict(os.environ, WOLFHERD_SOCKET=str(link / "mcp.sock")),
            self.assertRaises(ValueError),
        ):
            endpoint.socket_settings()
        self.assertEqual(self.sock.read_text(), "unrelated")

    def test_wrong_group_and_open_directory(self):
        import grp

        os.environ["WOLFHERD_SOCKET"] = str(self.sock)
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(self.sock))
            self.assertIsNone(endpoint.socket_settings().gid)
            with (
                patch.dict(
                    os.environ, WOLFHERD_SOCKET_GROUP=grp.getgrgid(os.getegid()).gr_name
                ),
                self.assertRaises(ValueError),
            ):
                endpoint.socket_settings()
            self.root.chmod(0o777)
            with self.assertRaises(ValueError):
                endpoint.socket_settings()
