import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from personal_agent.adapters.fake import FakeRuntime
from personal_agent.api import ControlAPI
from personal_agent.config import Config
from personal_agent.db import Store
from personal_agent.models import ControlError
from personal_agent.retention import delete_voice_receipt
from personal_agent.voice_clarification import VoiceQuestion


REPO = "Owner/Fixture"
SESSION = "2445b79e-4b74-4e77-972c-d0959d5808f1"


class OperatorControlsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = Config(self.root, "codex", automatic=True)
        self.store = Store(self.root / "state.sqlite3")
        self.store.migrate()
        self.api = ControlAPI(self.config, self.store, FakeRuntime())
        delegation = self.api.dispatch({"op": "delegate", "repository": REPO, "issues": [1],
                                        "idempotency_key": "fixture", "policy": {"1": {"paths": ["a.py"], "test": ["true"]}}})["delegation"]
        self.delegation = delegation["id"]
        self.job = delegation["jobs"][0]["id"]

    def control(self, action, priority=None, confirm=True):
        return self.api.dispatch(dict(op="job-control", job_id=self.job, action=action,
                                      reason="fixture operator action", priority=priority, confirmed=confirm))

    def blocker(self):
        self.store.update_job(self.job, "queued", "running", session_id=SESSION, base_sha="a" * 40)
        self.store.blocker(self.job, SESSION, {"question": "Style?", "context": "Fixture", "options": ["brief", "full"],
                                             "recommendation": "brief", "consequence": "Wait"})
        identifier = self.store.latest_question(self.job)["id"]
        self.store.expose_question(identifier, "Which style?")
        return identifier

    def test_pause_resume_preserves_blocker_and_report_includes_confirmed_decision(self):
        identifier = self.blocker()
        self.assertEqual(self.control("pause")["status"], "paused")
        self.assertEqual(self.store.pending_automatic(), [])
        self.assertEqual(self.control("resume")["status"], "awaiting_clarification")
        self.assertEqual(self.store.report(self.delegation)["blockers"][0]["question"], "Which style?")
        self.store.answer(identifier, self.job, SESSION, "brief")
        report = self.store.report(self.delegation)
        self.assertEqual(report["blockers"], [])
        self.assertEqual(report["decisions"][0]["choice"], "brief")
        self.assertEqual(report["jobs"][0]["session_id"], SESSION)

    def test_running_cancel_survives_restart_and_preserves_the_session(self):
        self.control("prioritize", 50)
        self.store.update_job(self.job, "queued", "running", session_id=SESSION, worktree="fixture")
        with self.assertRaises(ControlError):
            self.control("cancel", confirm=False)
        self.assertEqual(self.control("cancel")["requested_action"], "cancel")
        reopened = Store(self.store.path)
        reopened.recover_interrupted()
        job = reopened.job(self.job)
        self.assertEqual((job["status"], job["session_id"], job["worktree"], job["priority_override"]),
                         ("canceled", SESSION, "fixture", 50))

    def test_publication_claim_and_confirmed_pause_after_failed_publish(self):
        self.store.update_job(self.job, "queued", "running")
        self.store.update_job(self.job, "running", "ready_for_pr", head_sha="a" * 40, tests='["true"]')
        self.assertTrue(self.store.claim_publication(self.job))
        self.assertEqual(self.control("pause")["requested_action"], "pause")
        self.assertEqual(self.store.settle_control(self.job)["status"], "ready_for_pr")
        self.store.end_publication(self.job)
        self.assertEqual(self.store.settle_control(self.job)["status"], "paused")
        self.assertEqual(self.control("resume")["status"], "ready_for_pr")

    def test_retry_backoff_is_bounded_and_durable(self):
        self.store.update_job(self.job, "queued", "running")
        self.assertTrue(self.store.schedule_retry(self.job, "running", "timeout"))
        self.assertEqual(Store(self.store.path).pending_automatic(), [])
        for _ in range(2):
            self.assertTrue(self.store.schedule_retry(self.job, "queued", "timeout"))
        self.assertFalse(self.store.schedule_retry(self.job, "queued", "timeout"))

    def test_decisions_and_snooze_require_confirmation_and_persist(self):
        payload = dict(op="decision", repository=REPO, name="database", decision="Use PostgreSQL", confirmed=False)
        with self.assertRaises(ControlError):
            self.api.dispatch(payload)
        self.api.dispatch({**payload, "confirmed": True})
        self.assertEqual(Store(self.store.path).project_decisions(REPO.lower()), {"database": "Use PostgreSQL"})
        self.api.dispatch({**payload, "decision": None, "confirmed": True})
        self.assertEqual(self.store.project_decisions(REPO), {})
        now = datetime.now(UTC)
        snooze = dict(op="contact-snooze", channel="voice", until=(now + timedelta(hours=1)).isoformat(), confirmed=True)
        self.api.dispatch(snooze)
        self.assertTrue(Store(self.store.path).snoozed("voice", now.timestamp()))
        self.assertFalse(self.store.snoozed("discord", now.timestamp()))
        self.api.dispatch({**snooze, "until": None})
        self.assertFalse(self.store.snoozed("voice", datetime.now(UTC).timestamp()))

    def test_delete_voice_receipt_keeps_the_confirmed_answer(self):
        identifier = self.blocker()
        state = self.root / "contact-voice" / identifier
        state.mkdir(parents=True, mode=0o700)
        VoiceQuestion(identifier, self.job, SESSION, "Which style?", ("brief", "full")).receipt(state, "brief")
        self.store.answer(identifier, self.job, SESSION, "brief")
        self.assertTrue(delete_voice_receipt(self.config, self.store, identifier)["receipt_deleted"])
        self.assertFalse((state / "answer.json").exists())
        self.assertEqual(self.store.question(identifier)["choice"], "brief")
