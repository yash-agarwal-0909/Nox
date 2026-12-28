import contextlib
import io
import json
import unittest
from unittest.mock import patch

from scripts import sprite_preflight as preflight


GATEWAY = "http://sprite.internal/v1/gateway/github/conn_fixture"


def discovery(url: str = GATEWAY) -> dict:
    return {"match": "connected", "connector": {"gateway_base_url": url, "credential": "fixture-secret"}}


class PreflightTests(unittest.TestCase):
    def test_reads_chatgpt_status_from_stderr_without_key_overrides(self):
        with patch.object(preflight.os, "environ", {"OPENAI_API_KEY": "private", "CODEX_API_KEY": "private"}), \
             patch.object(preflight.subprocess, "run") as command:
            command.return_value.returncode = 0
            command.return_value.stdout = "Logged in using ChatGPT"
            self.assertEqual(preflight.saved_codex_login(), "chatgpt")
        self.assertEqual(command.call_args.args[0], ("codex", "login", "status"))
        self.assertEqual(command.call_args.kwargs["env"], {})
        self.assertEqual(command.call_args.kwargs["stderr"], preflight.subprocess.STDOUT)

    def test_does_not_print_discovery_fields_or_github_response(self):
        with patch.object(preflight, "run", side_effect=[
            (0, json.dumps(discovery())),
            (0, '{"full_name":"Owner/Fixture", "other":"private"}\n200'),
        ]) as command:
            report = preflight.connector_probe("github", "/repos/owner/fixture")
        self.assertEqual(report, {"match": "connected", "internal_http_gateway": True,
                                  "read_http_status": 200, "repository_identity_verified": True})
        request = command.call_args.args
        self.assertEqual(request[-1], GATEWAY + "/repos/owner/fixture")
        self.assertNotIn("--location", request)
        self.assertNotIn("--header", request)

    def test_rejects_external_or_unexpected_connector_paths(self):
        for url in (
            "https://api.sprites.dev/v1/gateway/github/conn_fixture",
            "http://sprite.internal.evil/v1/gateway/github/conn_fixture",
            "http://sprite.internal/v1/gateway/telnyx/conn_fixture",
            GATEWAY + "/../other", GATEWAY + "?credential=private",
        ):
            with self.subTest(url=url), patch.object(preflight, "run", return_value=(0, json.dumps(discovery(url)))) as command:
                self.assertFalse(preflight.connector_probe("github", "/repos/owner/fixture")["internal_http_gateway"])
                command.assert_called_once()

    def test_reports_discovery_failure_without_running_curl(self):
        for response, state in (((0, '{"match":"restricted"}'), "restricted"),
                                ((0, "invalid"), "invalid_discovery"),
                                ((127, ""), "unverified")):
            with self.subTest(state=state), patch.object(preflight, "run", return_value=response) as command:
                self.assertEqual(preflight.connector_probe("telnyx", "/unused")["match"], state)
                command.assert_called_once()

    def test_push_probe_never_writes_a_remote_ref(self):
        with patch.object(preflight, "run", return_value=(0, "")) as command:
            self.assertEqual(preflight.git_probe("owner/fixture", "ssh"), {"checkout": True, "push_dry_run": True})
        clone, _, push = [call.args for call in command.call_args_list]
        self.assertIn("git@github.com:owner/fixture.git", clone)
        self.assertIn("--dry-run", push)
        self.assertIn("--no-verify", push)
        self.assertRegex(push[-1], r"^HEAD:refs/heads/personal-agent-preflight-[0-9a-f]{32}$")

    def test_missing_authorized_repo_yields_unverified_gate(self):
        with patch.object(preflight.sys, "argv", ["preflight"]), \
             patch.object(preflight, "run", return_value=(127, "")), \
             patch.object(preflight, "git_probe") as git_probe, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(preflight.main(), 1)
        git_probe.assert_not_called()
        self.assertIsNone(json.loads(output.getvalue())["git_repository_access"])


if __name__ == "__main__":
    unittest.main()
