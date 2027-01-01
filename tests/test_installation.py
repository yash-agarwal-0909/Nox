import json
import runpy
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from nox.adapters.fake import FakeRuntime
from nox.api import ControlAPI
from nox.config import Config, ConfigError
from nox.db import Store
from nox.installer import BEGIN, Layout, install, legacy_layout, prepare_legacy_upgrade, uninstall
from nox.models import ControlError
from nox.supervisor import Supervisor


ROOT = Path(__file__).resolve().parents[1]
REPO = "Owner/Fixture"


class SetupWizardTests(unittest.TestCase):
    def test_voice_endpoint_uses_dedicated_port_and_reuses_legacy_endpoint(self):
        wizard = runpy.run_path(str(ROOT / "setup-nox.py"))
        configure_receiver = wizard["configure_receiver_url"]
        main = {"endpoint": {"port": 8080, "protocol": "http"}, "exposure": "sprite"}
        url = "https://nox-voice--dev--default--org.sprites.app"
        for existing_port in (None, 8080):
            with self.subTest(existing_port=existing_port):
                port = existing_port or 8082
                receiver = {"endpoint": {"port": port, "protocol": "http"}, "exposure": "public", "public_url": url}
                after = {"http": main, "nox-voice": receiver}
                before = after if existing_port else {"http": main}
                with patch.dict(configure_receiver.__globals__, {
                    "read_json": Mock(side_effect=[{"services": before}, {"services": after}]),
                    "run": Mock(), "approve": Mock(),
                }):
                    self.assertEqual(configure_receiver("fly", "org", "dev", name="nox-voice", port=8082,
                                                        legacy_port=8080, path="/telnyx"), (url + "/telnyx", port))
                    command = configure_receiver.__globals__["run"]
                    if existing_port:
                        command.assert_not_called()
                    else:
                        command.assert_has_calls([
                            call("fly", "sprites", "services", "register", "-o", "org", "-s", "dev", "nox-voice",
                                 "--port", "8082", "--protocol", "http"),
                            call("fly", "sprites", "config", "update", "-o", "org", "dev", "--public-service", "nox-voice"),
                        ])


class InstallationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="pa-install-")
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.layout = Layout(self.home, self.home / "data", self.home / "codex", self.home / "config.toml")
        self.layout.config.write_text('runtime = "codex"\nstate_dir = "state"\nallowed_repositories = ["Owner/Fixture"]\n')

    def test_idempotent_install_and_selective_uninstall_preserve_existing_guidance(self):
        self.layout.codex.mkdir()
        base = self.layout.codex / "AGENTS.md"
        base.write_bytes(b"Base guidance\n")
        active = self.layout.codex / "AGENTS.override.md"
        active.write_bytes(b"Previously configured guidance without a newline")
        with patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": str(self.home / "claude")}):
            first = install(self.layout, ROOT, False, False, claude_skills=True)
        self.assertEqual(install(self.layout, ROOT, False, False), first)
        claude_skill = self.home / "claude/skills/nox-delegate/SKILL.md"
        self.assertEqual(claude_skill.read_bytes(), self.layout.skill("nox-delegate").read_bytes())
        self.assertEqual(active.read_bytes().count(BEGIN), 1)
        self.assertEqual((self.layout.data / "backups/AGENTS.override.md.original").read_bytes(),
                         b"Previously configured guidance without a newline")
        cli = subprocess.run([str(self.layout.binary("nox")), "--help"], capture_output=True, text=True, timeout=5)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertIn("doctor", cli.stdout)
        self.assertTrue((self.home / "state/state.sqlite3").is_file())
        modified = self.layout.skill("nox-status")
        modified.write_text("User-edited skill\n")
        self.assertEqual(uninstall(self.layout), [str(modified)])
        self.assertEqual(active.read_bytes(), b"Previously configured guidance without a newline")
        self.assertEqual(base.read_bytes(), b"Base guidance\n")
        self.assertEqual(modified.read_text(), "User-edited skill\n")
        self.assertFalse(self.layout.binary("nox").exists())
        self.assertFalse(claude_skill.exists())
        self.assertTrue((self.home / "state/state.sqlite3").is_file())

    def test_rename_migration_keeps_existing_worktree_paths_and_provider_settings(self):
        layout = Layout(self.home, self.home / "data" / "nox", self.layout.codex,
                        self.home / "config" / "nox" / "config.toml")
        legacy = legacy_layout(layout)
        legacy.config.parent.mkdir(parents=True)
        legacy.data.mkdir(parents=True)
        legacy.manifest.write_text(json.dumps({"format": 1, "revision": "a" * 20}))
        legacy.config.write_text('runtime = "codex"\nstate_dir = "saved-state"\n')
        discord = 'recipient_id = "100000000000000001"\n'
        voice = 'webhook_url = "https://example.test/telnyx"\n'
        legacy.config.with_name("discord.toml").write_text(discord)
        legacy.config.with_name("voice-test.toml").write_text(voice)

        upgraded, revision = prepare_legacy_upgrade(layout)
        self.assertEqual((upgraded, revision), (legacy, "a" * 20))
        self.assertEqual(Config.load(layout.config).state_dir, legacy.config.parent / "saved-state")
        self.assertEqual(layout.config.with_name("discord.toml").read_text(), discord)
        self.assertEqual(layout.config.with_name("voice.toml").read_text(), voice)
        self.assertEqual(layout.config.with_name("voice.toml").stat().st_mode & 0o777, 0o600)
        self.assertEqual(prepare_legacy_upgrade(layout), (legacy, revision))
        layout.config.with_name("discord.toml").write_text("owner edit")
        with self.assertRaisesRegex(ConfigError, "Refusing to replace"):
            prepare_legacy_upgrade(layout)
        self.assertEqual(layout.config.with_name("discord.toml").read_text(), "owner edit")

    def test_installer_refuses_to_replace_unowned_command(self):
        binary = self.layout.binary("nox")
        binary.parent.mkdir(parents=True)
        binary.write_text("Unrelated program\n")
        with self.assertRaisesRegex(ConfigError, "unowned or modified"):
            install(self.layout, ROOT, False, False)
        self.assertEqual(binary.read_text(), "Unrelated program\n")
        self.assertFalse(self.layout.manifest.exists())


class SupervisionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="pa-supervise-")
        self.addCleanup(folder.cleanup)
        state = Path(folder.name)
        self.store = Store(state / "state.sqlite3")
        self.store.migrate()
        self.config = Config(state, "codex", automatic=True, sprite_lease=True)
        self.spec = {"op": "delegate", "repository": REPO, "issues": [1], "idempotency_key": "detached-test",
                     "policy": {"1": {"paths": ["sample.py"], "test": ["python3", "sample.py"], "depends_on": []}}}

    def test_policy_is_validated_before_queueing_and_idempotent_replay_does_not_wake(self):
        wake = Mock()
        api = ControlAPI(self.config, self.store, FakeRuntime(), wake=wake)
        with self.assertRaises(ControlError):
            api.dispatch({**self.spec, "policy": {"2": self.spec["policy"]["1"]}})
        self.assertEqual(self.store.delegations(), [])
        submitted = api.dispatch(self.spec)
        self.assertTrue(submitted["created"])
        self.assertFalse(api.dispatch(self.spec)["created"])
        wake.assert_called_once()
        with self.assertRaisesRegex(ControlError, "different request"):
            api.dispatch({**self.spec, "policy": {"1": {**self.spec["policy"]["1"], "priority": 5}}})

    def test_detached_supervisor_drains_approved_policy_and_records_lease(self):
        runtime = Mock()
        supervisor = Supervisor(self.config, self.store, runtime)
        api = ControlAPI(self.config, self.store, FakeRuntime(), wake=supervisor.wake)

        def execute(identifier, policy):
            self.assertEqual(policy, self.spec["policy"])
            job_id = self.store.status(identifier)["jobs"][0]["id"]
            self.store.update_job(job_id, "queued", "running")
            self.store.update_job(job_id, "running", "ready_for_pr")
            self.store.update_job(job_id, "ready_for_pr", "pr_created", pr_url="https://github.com/Owner/Fixture/pull/1")
            return {"failures": {}}

        with patch("nox.supervisor.Backlog") as runner, patch("nox.supervisor.GitHub.discover"), \
             patch("nox.supervisor.lease_command") as lease:
            runner.return_value.run.side_effect = execute
            supervisor.start()
            try:
                identifier = api.dispatch(self.spec)["delegation"]["id"]
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    plan = self.store.backlog(identifier, json.dumps(self.spec["policy"], sort_keys=True))
                    if plan["lease_released_at"]:
                        break
                    time.sleep(0.02)
                self.assertIsNotNone(plan["lease_acquired_at"])
                self.assertIsNotNone(plan["lease_released_at"])
                self.assertEqual(self.store.status(identifier)["status"], "completed")
                self.assertEqual(lease.call_args_list, [call("--for", "10m"), call("--release")])
            finally:
                supervisor.stop()
