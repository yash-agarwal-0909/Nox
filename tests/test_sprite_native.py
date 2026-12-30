import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from personal_agent import checkpoints
from personal_agent.cli import main
from personal_agent.commands import CommandResult
from personal_agent.config import Config
from personal_agent.models import ControlError
from personal_agent.sprite_automation import NAME, Recheck
from personal_agent.sprite_connectors import gateway_prefix
from personal_agent.worker import worker_lock


def listed(*items):
    return CommandResult(0, json.dumps({"automations": items}).encode())


class AutomationTests(unittest.TestCase):
    def setUp(self):
        self.paths = ["/home/sprite/bin/personal-agent", "/home/sprite/profile/config.toml"]
        self.recheck = Recheck("example-org", "example-sprite", "Asia/Kolkata", "*/15 * * * *",
                               *(Path(path) for path in self.paths))
        self.item = {
            "name": NAME, "enabled": True, "next_run_at": "2026-12-29T11:00:00Z",
            "when": {"type": "cron", "expression": "*/15 * * * *", "timezone": "Asia/Kolkata"},
            "action": {"type": "exec", "argv": self.recheck.argv, "after": "none", "timeout": 60},
        }

    @patch("personal_agent.sprite_automation.run_command")
    def test_provisions_once_and_leaves_work_to_normal_idle_policy(self, fly):
        fly.side_effect = [listed(), CommandResult(0, b""), listed(self.item), listed(self.item)]
        self.assertTrue(self.recheck.provision(paused=False)["ready"])
        self.assertTrue(self.recheck.provision(paused=False)["ready"])
        create = fly.call_args_list[1].args[0]
        self.assertEqual(create[1:], ["sprites", "automations", "create", "-o", "example-org", "--json",
                         "example-sprite", NAME, "--cron", "*/15 * * * *", "--timezone", "Asia/Kolkata",
                         "--exec", "--after", "none", "--timeout", "60s", "--",
                         self.paths[0], "--config", self.paths[1], "wake", "--wait"])
        self.assertEqual([call.args[0][3] for call in fly.call_args_list], ["list", "create", "list", "list"])

    @patch("personal_agent.sprite_automation.run_command")
    def test_full_sprite_and_drift_never_issue_a_write(self, fly):
        wrong_schedule = {**self.item, "when": {**self.item["when"], "timezone": "UTC"}}
        wrong_action = {**self.item, "action": {**self.item["action"], "after": "sleep"}}
        cases = [(listed(*({"name": str(index)} for index in range(10))), "automation_limit"),
                 (listed(wrong_schedule), "automation_needs_review"),
                 (listed(wrong_action), "automation_needs_review"),
                 (CommandResult(1, b""), "automation_read_failed")]
        for reply, error in cases:
            with self.subTest(error=error):
                fly.reset_mock()
                fly.return_value = reply
                with self.assertRaises(ControlError) as failure:
                    self.recheck.provision(paused=False)
                self.assertEqual(failure.exception.code, error)
                fly.assert_called_once_with(self.recheck.fly("list"))

    @patch("personal_agent.sprite_automation.run_command")
    def test_doctor_is_read_only_and_reports_paused_state_without_local_config(self, fly):
        fly.return_value = listed({**self.item, "enabled": False, "last_exit_code": 0})
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["--config", "/missing", "doctor", "automation", "example-org", "example-sprite",
                                   "--timezone", "Asia/Kolkata", "--agent-bin", self.paths[0],
                                   "--agent-config", self.paths[1]]), 1)
        report = json.loads(output.getvalue())
        self.assertEqual((report["status"], report["last_exit_code"]), ("paused", 0))
        self.assertNotIn("argv", report)
        fly.assert_called_once_with(self.recheck.fly("list"))
        fly.return_value = listed({**self.item, "when": {**self.item["when"], "timezone": "UTC"}})
        self.assertTrue(replace(self.recheck, timezone="Etc/UTC").inspect()["ready"])


class CheckpointTests(unittest.TestCase):
    @patch("personal_agent.checkpoints.subprocess.run")
    def test_creation_needs_terminal_and_idle_worker(self, sprite_env):
        with tempfile.TemporaryDirectory() as folder:
            config = Config(Path(folder))
            with patch("personal_agent.checkpoints.os.isatty", return_value=False):
                with self.assertRaisesRegex(ControlError, "direct interactive Sprite SSH shell"):
                    checkpoints.create_checkpoint(config, "before upgrade")
            with patch("personal_agent.checkpoints.os.isatty", return_value=True):
                with worker_lock(config), self.assertRaisesRegex(ControlError, "Another worker is active"):
                    checkpoints.create_checkpoint(config, "before upgrade")
                checkpoints.create_checkpoint(config, "before upgrade")
            sprite_env.assert_called_once_with(
                ["sprite-env", "checkpoints", "create", "--comment", "before upgrade"],
                check=True, timeout=120,
            )

    def test_diff_uses_read_only_mount_and_rejects_escaping_symlink(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            live = root / "live"
            live.write_text("new\n")
            mounts = root / "mounts"
            checkpoint = mounts / "v1"
            saved = checkpoint / live.relative_to("/")
            saved.parent.mkdir(parents=True)
            saved.write_text("previous\n")
            args = argparse.Namespace(checkpoint_action="diff", checkpoint_id="v1", path=live)
            with patch.object(checkpoints, "CHECKPOINT_ROOT", mounts):
                with self.assertRaisesRegex(ControlError, "not mounted read-only"):
                    checkpoints.inspect_checkpoints(args)
                with patch.object(checkpoints.os, "statvfs", return_value=SimpleNamespace(f_flag=os.ST_RDONLY)), \
                     patch("personal_agent.checkpoints.subprocess.run", return_value=SimpleNamespace(returncode=1)) as diff:
                    self.assertEqual(checkpoints.inspect_checkpoints(args), 1)
                    diff.assert_called_once_with(["diff", "-u", "--", str(saved), str(live)], check=False)
                    saved.unlink()
                    saved.symlink_to(live)
                    with self.assertRaisesRegex(ControlError, "within the checkpoint"):
                        checkpoints.inspect_checkpoints(args)


class ConnectorTests(unittest.TestCase):
    def test_gateway_disallows_external_prefixes_and_wrong_providers(self):
        for provider in ("github", "discord", "telnyx", "deepgram"):
            prefix = f"/v1/gateway/{provider}/discovered-id"
            self.assertEqual(gateway_prefix("http://sprite.internal" + prefix + "/", provider), prefix)
            for origin, suffix in (("https://api.sprites.dev", ""), ("http://sprite.internal@fake.test", ""),
                                   ("http://sprite.internal", "?"), ("http://sprite.internal", "/../")):
                with self.subTest(provider=provider, origin=origin, suffix=suffix), self.assertRaises(ValueError):
                    gateway_prefix(origin + prefix + suffix, provider)
            with self.assertRaises(ValueError):
                gateway_prefix("http://sprite.internal" + prefix, "wrong")


class LimitPreviewTests(unittest.TestCase):
    def test_previews_never_run_fly(self):
        script = Path(__file__).resolve().parents[1] / "scripts/sprite_limits.py"
        env = {**os.environ, "FLY_CLI": "/missing/fly"}
        egress = subprocess.run([sys.executable, str(script), "egress", "new-org", "new-sprite",
                                 "--voice-callback-host", "voice.example.org"],
                                env=env, text=True, capture_output=True, check=True)
        command, _, rules = egress.stdout.partition("\n")
        self.assertIn("network-policy set -o new-org new-sprite --file -", command)
        self.assertEqual([rule["domain"] for rule in json.loads(rules)["rules"]],
                         ["sprite.internal", "github.com", "api.github.com", "chatgpt.com",
                          "auth.openai.com", "voice.example.org"])
        for warning in ("network_policy_read_only", "warm-stopped", "extra-ca.pem", "mTLS"):
            self.assertIn(warning, egress.stderr)
        spend = subprocess.run([sys.executable, str(script), "spend", "new-org", "new-sprite", "--usd", "10.50"],
                               env=env, text=True, capture_output=True, check=True)
        self.assertIn("spend-limit set -o new-org new-sprite 10.50", spend.stdout)
