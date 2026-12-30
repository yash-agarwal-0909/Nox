import errno
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from personal_agent.adapters.base import RuntimeStatus
from personal_agent.adapters.fake import FakeRuntime
from personal_agent.api import ControlAPI, ControlServer, decode_message, request
from personal_agent.config import Config
from personal_agent.db import Store
from personal_agent.models import ControlError, DelegationRequest


REPO = "Owner/Fixture"
SUBMISSION = {
    "op": "delegate", "repository": REPO, "issues": [17, 2],
    "constraints": "One branch per issue", "idempotency_key": "fixture-1",
}


class StoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="pa-db-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = Store(self.root / "state.sqlite3")
        self.store.migrate()

    def test_duplicate_concurrent_submit_persists_one_copy(self):
        work = DelegationRequest(REPO, (17, 2), "fixture", "fixture-1")
        with ThreadPoolExecutor(max_workers=6) as workers:
            replies = list(workers.map(self.store.submit, [work] * 8))
        self.assertEqual(sum(reply["created"] for reply in replies), 1)
        delegation = replies[0]["delegation"]
        self.assertTrue(all(reply["delegation"] == delegation for reply in replies))
        self.assertEqual([job["issue_number"] for job in delegation["jobs"]], [17, 2])
        with closing(self.store.connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM delegations").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0], 2)

    def test_newer_schema_is_rejected_without_resetting_state(self):
        with closing(self.store.connect()) as db:
            db.execute("PRAGMA user_version = 99")
        with self.assertRaisesRegex(ControlError, "newer"):
            self.store.migrate()
        with closing(self.store.connect()) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 99)

    def test_health_reflects_store_and_runtime_availability(self):
        class UnavailableRuntime:
            def check_available(self):
                return RuntimeStatus(name="unavailable", available=False)

        api = ControlAPI(Config(self.root), self.store, UnavailableRuntime())
        result = api.dispatch({"op": "health"})
        self.assertFalse(result["ready"])
        self.assertTrue(result["database_ready"])
        self.store.path.unlink()
        self.assertFalse(api.dispatch({"op": "health"})["database_ready"])
        self.assertFalse(self.store.path.exists())

    def test_control_state_survives_reopening_the_database(self):
        config = Config(self.root)
        api = ControlAPI(config, self.store, FakeRuntime())
        snapshot = api.dispatch(SUBMISSION)["delegation"]
        reopened = Store(self.store.path)
        reopened.migrate()
        restarted = ControlAPI(config, reopened, FakeRuntime())
        self.assertNotEqual(api.instance_id, restarted.instance_id)
        self.assertEqual(restarted.dispatch({"op": "status", "delegation_id": snapshot["id"]}), snapshot)
        self.assertEqual(restarted.dispatch(SUBMISSION), {"created": False, "delegation": snapshot})

    def test_invalid_requests_and_idempotency_conflict(self):
        api = ControlAPI(Config(self.root), self.store, FakeRuntime())
        cases = [
            ({**SUBMISSION, "repository": "../Fixture"}, "invalid_request"),
            ({**SUBMISSION, "issues": [True]}, "invalid_request"),
            ({**SUBMISSION, "issues": [5, 5]}, "invalid_request"),
            ({**SUBMISSION, "issues": [1 << 63]}, "invalid_request"),
            ({**SUBMISSION, "constraints": "\ud800"}, "invalid_request"),
            ({**SUBMISSION, "action": "merge"}, "invalid_request"),
            ({"op": "status", "delegation_id": "0" * 32}, "not_found"),
        ]
        for payload, code in cases:
            with self.subTest(payload=payload), self.assertRaises(ControlError) as error:
                api.dispatch(payload)
            self.assertEqual(error.exception.code, code)

        api.dispatch(SUBMISSION)
        other = {**SUBMISSION, "repository": "Other/Fixture", "idempotency_key": "other-repository"}
        self.assertEqual(api.dispatch(other)["delegation"]["repository"], "Other/Fixture")
        with self.assertRaises(ControlError) as error:
            api.dispatch({**SUBMISSION, "issues": [19]})
        self.assertEqual(error.exception.code, "idempotency_conflict")


class ConfigTests(unittest.TestCase):
    def test_loads_relative_state_and_accepts_legacy_repository_field(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "config.toml"
            file.write_text('state_dir = "data"\nallowed_repositories = ["Owner/Fixture"]\n')
            legacy = Config.load(file)
            self.assertEqual(legacy.state_dir, Path(folder) / "data")

            file.write_text('state_dir = "data"\n')
            self.assertEqual(Config.load(file), legacy)

    def test_socket_verification_refuses_different_uid(self):
        with patch("personal_agent.api.peer_uid", return_value=os.geteuid() + 1):
            self.assertFalse(ControlServer.verify_request(None, None, ""))


class ProcessTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="pa-test-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.bind(str(self.root / "sandbox-probe.sock"))
        except OSError as exc:
            if exc.errno in (errno.EPERM, errno.EACCES):
                self.skipTest("This environment denies Unix socket bind")
            raise
        self.config_path = self.root / "config.toml"
        self.config_path.write_text('state_dir = "state"\n')
        self.config = Config.load(self.config_path)
        self.service_cmd = [sys.executable, "-m", "personal_agent.main", "--config", str(self.config_path)]

    def start(self):
        process = subprocess.Popen(self.service_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(self.stop, process)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if process.poll() is not None:
                self.fail(f"service exited early: {process.communicate()[0]}")
            try:
                health = request(self.config.socket_path, {"op": "health"}, timeout=0.25)
                if health["ready"]:
                    return process, health
            except ControlError:
                pass
            time.sleep(0.025)
        self.fail("service never became ready")

    @staticmethod
    def stop(process):
        if process.poll() is None:
            process.terminate()
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate(timeout=5)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "personal_agent.cli", "--config", str(self.config_path), *args],
            capture_output=True, text=True, check=True, timeout=5,
        )

    def test_cli_delegation_survives_stop_and_restart(self):
        process, before = self.start()
        self.assertEqual(before["runtime"], {"name": "fake", "available": True})
        self.assertEqual(stat.S_IMODE(self.config.state_dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.config.socket_path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.config.state_dir / "state.sqlite3").stat().st_mode), 0o600)

        delegate = ("delegate", "--repo", REPO, "--issue", "17", "--issue", "2", "--idempotency-key", "demo")
        original = json.loads(self.cli(*delegate).stdout)
        self.assertTrue(original["created"])
        snapshot = original["delegation"]
        self.assertEqual([job["status"] for job in snapshot["jobs"]], ["queued", "queued"])
        self.stop(process)
        self.assertEqual(process.returncode, 0)
        self.assertFalse(self.config.socket_path.exists())

        _, after = self.start()
        self.assertNotEqual(before["instance_id"], after["instance_id"])
        self.assertEqual(json.loads(self.cli("status", snapshot["id"]).stdout), snapshot)
        self.assertEqual(json.loads(self.cli(*delegate).stdout), {"created": False, "delegation": snapshot})

    def test_crash_recovery_and_second_instance_guard(self):
        process, _ = self.start()
        snapshot = request(self.config.socket_path, SUBMISSION)["delegation"]
        duplicate = subprocess.run(self.service_cmd, capture_output=True, text=True, timeout=5)
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertIn("already using", duplicate.stderr)
        process.kill()
        process.communicate(timeout=5)
        self.assertTrue(self.config.socket_path.is_socket())
        self.start()
        self.assertEqual(request(self.config.socket_path, {"op": "status", "delegation_id": snapshot["id"]}), snapshot)

    def test_malformed_wire_request_does_not_kill_service(self):
        self.start()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(3)
            client.connect(str(self.config.socket_path))
            client.sendall(b"[invalid\n")
            with client.makefile("rb") as file:
                self.assertEqual(decode_message(file.readline())["error"]["code"], "invalid_message")
        self.assertTrue(request(self.config.socket_path, {"op": "health"})["ready"])
