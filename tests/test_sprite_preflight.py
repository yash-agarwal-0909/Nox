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
            self.assertEqual(preflight.saved_codex_login(), ("chatgpt", 0))
        self.assertEqual(command.call_args.args[0], ("codex", "login", "status"))
        self.assertEqual(command.call_args.kwargs["env"], {})
        self.assertEqual(command.call_args.kwargs["stderr"], preflight.subprocess.STDOUT)

    def test_distinguishes_signed_out_from_unrecognized_error(self):
        with patch.object(preflight, "run", side_effect=[(1, "Not logged in"), (1, "Couldn't load config")]):
            self.assertEqual(preflight.saved_codex_login(), ("signed_out", 1))
            self.assertEqual(preflight.saved_codex_login(), ("unverified", 1))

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
            result = preflight.git_probe("owner/fixture", "ssh")
        self.assertTrue(result["checkout"])
        self.assertTrue(result["push_dry_run"])
        clone, _, push = [call.args for call in command.call_args_list]
        self.assertIn("git@github.com:owner/fixture.git", clone)
        self.assertIn("--dry-run", push)
        self.assertIn("--no-verify", push)
        self.assertRegex(push[-1], r"^HEAD:refs/heads/personal-agent-preflight-[0-9a-f]{32}$")

    def test_auto_reuses_gh_only_when_normal_https_fails_and_keeps_errors_private(self):
        with patch.object(preflight.shutil, "which", return_value="/usr/bin/gh"), \
             patch.object(preflight, "run", side_effect=[
                 (128, "fatal: could not read Username for 'https://fixture-secret@github.com'"),
                 (0, ""), (0, ""), (0, ""),
             ]) as command:
            result = preflight.git_probe("owner/fixture", "auto")
        self.assertTrue(result["push_dry_run"])
        self.assertEqual([attempt["transport"] for attempt in result["attempts"]], ["https", "https-gh"])
        self.assertEqual(result["attempts"][0]["failure"], "credentials_unavailable_or_rejected")
        self.assertNotIn("fixture-secret", json.dumps(result))
        for call in (command.call_args_list[1], command.call_args_list[3]):
            self.assertIn("credential.helper=", call.args)
            self.assertIn("credential.https://github.com.helper=!gh auth git-credential", call.args)

    def test_telnyx_listing_access_denial_is_reported_separately_from_discovery(self):
        github = {"repository_identity_verified": True}
        telnyx = {"match": "connected", "internal_http_gateway": True, "read_http_status": 403}
        with patch.object(preflight.sys, "argv", ["preflight", "--repo", "owner/fixture"]), \
             patch.object(preflight, "connector_probe", side_effect=[github, telnyx]), \
             patch.object(preflight, "git_probe", return_value={"checkout": True, "push_dry_run": True}), \
             patch.object(preflight, "version", return_value="1.2.3"), \
             patch.object(preflight, "saved_codex_login", return_value=("chatgpt", 0)), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(preflight.main(), 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["telnyx_connector"]["read_http_status"], 403)
        self.assertEqual(report["telnyx_write_operations"], "unverified")

    def test_voice_only_reports_missing_deepgram_and_never_sends_write_requests(self):
        telnyx = discovery(GATEWAY.replace("/github/", "/telnyx/"))
        telnyx["connector"]["usage_snippet"] = "POST /v2/calls with a fixture-secret"
        deepgram = {"match": "available", "connector": {"setup_url": "fixture-secret"}}
        responses = [(0, json.dumps(telnyx)), (0, '{"error":"fixture-secret"}\n403'), (0, json.dumps(deepgram))]
        with patch.object(preflight.sys, "argv", ["preflight", "--voice-only"]), \
             patch.object(preflight, "run", side_effect=responses) as command, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(preflight.main(), 1)
        report = json.loads(output.getvalue())
        self.assertFalse(report["voice_connectors_discovered"])
        self.assertEqual(report["deepgram_connector"], {"match": "available"})
        self.assertEqual(report["telnyx_connector"]["read_http_status"], 403)
        self.assertEqual(report["telnyx_connector"]["examples_mention"], ["/calls"])
        self.assertEqual(report["voice_round_trip"], "unverified")
        self.assertNotIn("fixture-secret", output.getvalue())
        self.assertEqual(command.call_count, 3)
        find_telnyx, get_applications, find_deepgram = [call.args for call in command.call_args_list]
        self.assertEqual(find_telnyx, ("sprite-env", "connectors", "find", "telnyx"))
        self.assertEqual(find_deepgram, ("sprite-env", "connectors", "find", "deepgram"))
        self.assertEqual(get_applications[0], "curl")
        self.assertTrue(get_applications[-1].endswith(preflight.TELNYX_APPLICATION_LIST))
        self.assertNotIn("--request", get_applications)
        self.assertNotIn("--data", get_applications)

    def test_voice_discovery_success_does_not_claim_write_access(self):
        telnyx = {"match": "connected", "internal_http_gateway": True, "read_http_status": 403}
        deepgram = {"match": "connected", "internal_http_gateway": True}
        with patch.object(preflight, "connector_probe", side_effect=[telnyx, deepgram]), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(preflight.voice_preflight(), 0)
        report = json.loads(output.getvalue())
        self.assertTrue(report["voice_connectors_discovered"])
        self.assertEqual(report["telnyx_write_operations"], "unverified")
        self.assertEqual(report["voice_round_trip"], "unverified")

    def test_deepgram_smoke_round_trips_a_fixed_phrase_in_telephony_format(self):
        gateway = GATEWAY.replace("/github/", "/deepgram/")
        result = {"results": {"channels": [{"alternatives": [{"transcript": "The verification word is blue."}]}]}}
        audio = b"fixture audio"
        with patch.object(preflight, "run", return_value=(0, json.dumps(discovery(gateway)))), \
             patch.object(preflight, "deepgram_request", side_effect=[
                 (200, "audio/mulaw", audio), (200, "application/json", json.dumps(result).encode()),
             ]) as request:
            report = preflight.deepgram_smoke()
        self.assertTrue(report["deepgram_round_trip"])
        speak, listen = [call.args for call in request.call_args_list]
        for call in (speak, listen):
            self.assertEqual(call[0], "/v1/gateway/deepgram/conn_fixture")
            self.assertIn("encoding=mulaw&sample_rate=8000", call[1])
        self.assertTrue(speak[1].startswith("/v1/speak?"))
        self.assertTrue(listen[1].startswith("/v1/listen?"))
        self.assertEqual(listen[2:4], (audio, "audio/mulaw"))
        self.assertNotIn("transcript", report)

    def test_deepgram_smoke_never_transcribes_failed_or_oversize_synthesis(self):
        gateway = GATEWAY.replace("/github/", "/deepgram/")
        for response, reason in (
            ((403, "application/json", b"private"), "synthesis_rejected"),
            ((200, "audio/mulaw", b"x" * 40001), "unexpected_synthesized_audio"),
        ):
            with self.subTest(reason=reason), \
                 patch.object(preflight, "run", return_value=(0, json.dumps(discovery(gateway)))), \
                 patch.object(preflight, "deepgram_request", return_value=response) as request:
                report = preflight.deepgram_smoke()
            self.assertFalse(report["deepgram_round_trip"])
            self.assertEqual(report["failure"], reason)
            self.assertNotIn("private", json.dumps(report))
            request.assert_called_once()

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
