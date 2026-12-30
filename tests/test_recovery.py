import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from personal_agent.adapters.fake import FakeRuntime
from personal_agent.api import ControlAPI
from personal_agent.config import Config
from personal_agent.db import Store
from personal_agent.models import ControlError
from personal_agent.supervisor import Supervisor
from personal_agent.worker import worker_lock


REPO = "Owner/Fixture"
SESSION = "2445b79e-4b74-4e77-972c-d0959d5808f1"
ROOT = Path(__file__).resolve().parents[1]
POLICY = {"paths": ["module.py"], "test": ["python3", "-B", "module.py"], "depends_on": []}
QUESTION = {"question": "Which option?", "context": "Recovery fixture", "options": ["first", "second"],
            "recommendation": "first", "consequence": "Wait for the answer"}


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="pa-recover-")
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)
        self.config = Config(self.state, "codex", automatic=True)
        self.store = Store(self.state / "state.sqlite3")
        self.store.migrate()
        self.api = ControlAPI(self.config, self.store, FakeRuntime())

    def submission(self, *issues):
        return self.api.dispatch({
            "op": "delegate", "repository": REPO, "issues": list(issues),
            "idempotency_key": "recovery-" + "-".join(map(str, issues)), "policy": {str(issue): POLICY for issue in issues},
        })["delegation"]

    def supervise(self, callback):
        runtime = Mock()
        supervisor = Supervisor(self.config, Store(self.store.path), runtime)
        with patch("personal_agent.supervisor.Backlog") as backlog, patch("personal_agent.supervisor.GitHub.discover"):
            backlog.return_value.run.side_effect = callback
            self.assertFalse(supervisor.process_pending())
        return backlog.return_value.run

    def test_pauses_abandoned_worker_and_continues_independent_work(self):
        delegation = self.submission(1, 2)
        interrupted, independent = [job["id"] for job in delegation["jobs"]]
        worktree = self.state / "worktree"
        worktree.mkdir()
        (worktree / "module.py").write_text("# unfinished work\n")
        self.store.update_job(interrupted, "queued", "running", session_id=SESSION, worktree=str(worktree))

        def finish(identifier, policy):
            self.assertEqual(identifier, delegation["id"])
            self.assertEqual(self.store.job(interrupted)["status"], "paused")
            self.store.update_job(independent, "queued", "running")
            self.store.update_job(independent, "running", "ready_for_pr")
            self.store.update_job(independent, "ready_for_pr", "pr_created", pr_url="https://github.com/Owner/Fixture/pull/1")
            return {"failures": {}}

        self.supervise(finish).assert_called_once()
        paused = self.store.job(interrupted)
        self.assertEqual((paused["last_error"], paused["session_id"]), ("interrupted_worker", SESSION))
        self.assertEqual((worktree / "module.py").read_text(), "# unfinished work\n")
        self.assertEqual(self.store.job(independent)["status"], "pr_created")

    def test_review_and_verified_publication_are_durable_restart_work(self):
        review = self.submission(1)
        review_job = review["jobs"][0]["id"]
        self.store.update_job(review_job, "queued", "running", session_id=SESSION, base_sha="a" * 40)
        self.store.blocker(review_job, SESSION, QUESTION)
        publication = self.submission(2)
        verified = publication["jobs"][0]["id"]
        self.store.update_job(verified, "queued", "running")
        self.store.update_job(verified, "running", "ready_for_pr", head_sha="b" * 40, last_error="github_transport_error")
        self.store.supervisor_error(publication["id"], "github_transport_error")

        def continue_work(identifier, policy):
            if identifier == review["id"]:
                self.store.expose_question(self.store.latest_question(review_job)["id"], "Which option?")
            else:
                self.assertEqual(self.store.job(verified)["head_sha"], "b" * 40)
                self.store.update_job(verified, "ready_for_pr", "pr_created", pr_url="https://github.com/Owner/Fixture/pull/2")
            return {"failures": {}}

        replay = Supervisor(self.config, Store(self.store.path), Mock())
        with patch("personal_agent.supervisor.Backlog") as backlog, patch("personal_agent.supervisor.GitHub.discover"):
            backlog.return_value.run.side_effect = continue_work
            replay.process_pending()
            replay.process_pending()
            self.assertEqual([call.args[0] for call in backlog.return_value.run.call_args_list],
                             [review["id"], publication["id"]])
        self.assertEqual(self.store.job(review_job)["status"], "awaiting_clarification")
        self.assertEqual(self.store.latest_question(review_job)["status"], "awaiting_answer")

    def test_provider_limit_pauses_dispatch_across_restart_and_normal_wake(self):
        limited = self.submission(1)
        remaining = self.submission(2)
        self.supervise(lambda *_: {"failures": {1: "limit_reached"}}).assert_called_once()
        self.assertEqual(self.store.runtime_hold(), "limit_reached")
        self.api.dispatch({"op": "wake"})
        callback = Mock(return_value={"failures": {}})
        self.supervise(callback).assert_not_called()
        release = self.api.dispatch({"op": "wake", "after_runtime_recovery": True})
        self.assertEqual(release["released_runtime_hold"], "limit_reached")
        replay = self.supervise(callback)
        self.assertEqual([call.args[0] for call in replay.call_args_list], [limited["id"], remaining["id"]])

    def test_child_retains_lock_when_dispatcher_is_killed(self):
        child = (
            "import pathlib, time; "
            "root=pathlib.Path.cwd(); (root/'started').touch(); "
            "deadline=time.monotonic()+5; "
            "exec(\"while not (root/'release').exists() and time.monotonic() < deadline: time.sleep(.02)\")"
        )
        parent = (
            "import sys; from pathlib import Path; "
            "from personal_agent.commands import run_command; "
            "from personal_agent.config import Config; from personal_agent.worker import worker_lock; "
            "state=Path(sys.argv[1]); "
            "exec(\"with worker_lock(Config(state)): run_command([sys.executable, '-c', sys.argv[2]], cwd=state)\")"
        )
        process = subprocess.Popen([sys.executable, "-B", "-c", parent, str(self.state), child],
                                   env=os.environ | {"PYTHONPATH": str(ROOT / "src")})
        try:
            deadline = time.monotonic() + 3
            while not (self.state / "started").exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue((self.state / "started").exists())
            process.kill()
            process.wait(timeout=3)
            self.assertTrue(Supervisor(self.config, self.store, Mock()).process_pending())
            with self.assertRaisesRegex(ControlError, "Another worker"):
                with worker_lock(self.config):
                    self.fail("Interrupted worker lock was released too early")
        finally:
            (self.state / "release").touch()
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)
        deadline = time.monotonic() + 3
        supervisor = Supervisor(self.config, self.store, Mock())
        while supervisor.process_pending() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertFalse(supervisor.process_pending())
