import io
import os
import secrets
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from wolfherd import auth, cli, doctor, serve, status
from wolfherd.config import PROXY_VERSION, load_config


class AuthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "private/token"
        env = patch.dict(os.environ, WOLFHERD_TOKEN_FILE=str(self.path), HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        for key in (
            "MCP_PROXY_AUTH_TOKEN",
            "WOLFHERD_SOCKET",
            "WOLFHERD_SOCKET_GROUP",
            "MCP_PROXY_VERSION",
        ):
            os.environ.pop(key, None)

    def test_private_one_time_init(self):
        auth.init_token()
        before = auth.bearer()
        self.assertTrue(len(before) >= 32)
        if os.name == "posix":
            self.assertFalse(self.path.stat().st_mode & 0o077)
        with self.assertRaises(FileExistsError):
            auth.init_token()
        self.assertEqual(auth.bearer(), before)

    @unittest.skipUnless(os.name == "posix", "POSIX permission checks")
    def test_insecure_file_and_symlink_rejected(self):
        auth.init_token()
        self.path.chmod(0o644)
        with self.assertRaises(auth.CredentialError):
            auth.bearer()
        self.path.chmod(0o600)
        link = self.path.parent / "link"
        link.symlink_to(self.path)
        os.environ["WOLFHERD_TOKEN_FILE"] = str(link)
        with self.assertRaises(auth.CredentialError):
            auth.bearer()

    def test_no_anonymous_downgrade(self):
        with (
            patch.object(os, "execvpe") as execute,
            patch.object(subprocess, "call") as call,
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(serve.serve(), 1)
            auth.init_token()
            with patch.dict(os.environ, MCP_PROXY_VERSION="0.12.0"):
                self.assertEqual(serve.serve(), 1)
            for value in ("", "short", secrets.token_hex(32) + "\nextra"):
                with patch.dict(os.environ, MCP_PROXY_AUTH_TOKEN=value):
                    self.assertEqual(serve.serve(), 1)
            execute.assert_not_called()
            call.assert_not_called()

    def test_only_proxy_receives_value(self):
        auth.init_token()
        secret = auth.bearer()
        with (
            patch.object(os, "execvpe", side_effect=SystemExit) as execute,
            patch.object(subprocess, "call") as call,
        ):
            if os.name == "posix":
                with self.assertRaises(SystemExit):
                    serve.serve()
                _, args, env = execute.call_args.args
            else:
                serve.serve()
                args, env = call.call_args.args[0], call.call_args.kwargs["env"]
        self.assertIn("mcp-proxy==" + PROXY_VERSION, args)
        self.assertNotIn(secret, str(args))
        self.assertEqual(env["MCP_PROXY_AUTH_TOKEN"], secret)
        self.assertNotIn("MCP_PROXY_AUTH_TOKEN", os.environ)

    def test_refuse_other_destinations_before_loading_secret(self):
        with patch.object(status, "bearer") as read:
            for url in (
                "https://example.org/mcp",
                "http://localhost:9999/mcp",
                load_config().url + "?extra",
            ):
                self.assertFalse(status.check_endpoint(url).ok)
            read.assert_not_called()

    def test_doctor_propagates_readiness_failure(self):
        with patch.object(
            doctor,
            "check_endpoint",
            return_value=status.EndpointStatus("", False, "closed"),
        ) as probe:
            self.assertFalse(doctor.run_checks()[-1].ok)
            self.assertFalse(doctor.run_checks(smoke=True)[-1].ok)
            self.assertEqual(probe.call_args.kwargs["action"], "smoke")

    def test_no_implicit_or_unsafe_reset(self):
        with (
            patch("wolfherd.reset.check_endpoint") as call,
            redirect_stderr(io.StringIO()),
        ):
            with self.assertRaises(SystemExit):
                cli.main(["reset"])
            for value in ("", "0", "a`", "Global`*", "a" * 65, "a\nb"):
                self.assertNotEqual(cli.main(["reset", "--session", value]), 0)
            call.assert_not_called()

    def test_cli_never_overwrites_credentials(self):
        auth.init_token()
        before = auth.bearer()
        errors = io.StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit) as status_code:
            cli.main(["init-token"])
        self.assertEqual(status_code.exception.code, 2)
        self.assertIn("already exists", errors.getvalue())
        self.assertNotIn(before, errors.getvalue())
        self.assertEqual(auth.bearer(), before)
        with (
            patch("wolfherd.cli.init_token", side_effect=OSError),
            redirect_stderr(errors),
            self.assertRaises(SystemExit),
        ):
            cli.main(["init-token"])
        self.assertIn("cannot create", errors.getvalue())

    def test_no_false_success_from_runtime(self):
        auth.init_token()
        for code, stdout in (
            (0, ""),
            (2, ""),
            (0, "unexpected\n"),
            (1, "wolfherd-probe:0\n"),
        ):
            completed = subprocess.CompletedProcess([], code, stdout=stdout)
            with patch.object(subprocess, "run", return_value=completed):
                value = status.check_endpoint(load_config().url)
                self.assertFalse(value.ok)
                self.assertEqual(value.detail, "probe could not run")

    def test_invalid_socket_fails_before_probe(self):
        with (
            patch.dict(os.environ, WOLFHERD_SOCKET="../bad"),
            patch.object(status, "bearer") as read,
        ):
            self.assertFalse(status.check_endpoint(load_config().url).ok)
            read.assert_not_called()
            with self.assertRaises(ValueError):
                serve.build_command(load_config())

    def test_invalid_port_and_unsafe_templates(self):
        with redirect_stderr(io.StringIO()):
            with (
                patch.dict(os.environ, WOLFHERD_PORT="bad"),
                self.assertRaises(SystemExit),
            ):
                cli.main(["status"])
            for option, value in (
                ("--url", "http://example.org/mcp"),
                ("--name", "x\ny"),
                ("--mcp-proxy-version", "0.12.0"),
            ):
                with self.assertRaises(SystemExit):
                    cli.main(["client", "hermes", option, value])
