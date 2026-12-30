import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

from personal_agent.adapters.codex import CodexRuntime, RuntimeFailure
from personal_agent.adapters.fake import FakeRuntime
from personal_agent.api import ControlAPI, ControlServer
from personal_agent.config import Config
from personal_agent.db import Store
from personal_agent.models import ControlError, DelegationRequest
from personal_agent.voice_clarification import VoiceQuestion, VoiceReceipt, read_question


SESSION = "2445b79e-4b74-4e77-972c-d0959d5808f1"


class VoiceClarificationTests(unittest.TestCase):
    def test_literal_choices_are_resolved_without_a_model_call(self):
        question = VoiceQuestion("a" * 32, "b" * 32, SESSION, "Choose a channel.", ("email", "in-app"))
        runtime = Mock(spec=CodexRuntime)
        self.assertEqual(question.recognize("Option two.", runtime=runtime), "in-app")
        self.assertEqual(question.recognize("In app.", runtime=runtime), "in-app")
        self.assertIsNone(question.recognize("", runtime=runtime))
        ambiguous = VoiceQuestion("a" * 32, "b" * 32, SESSION, "Choose.", ("second", "one"))
        self.assertIsNone(ambiguous.recognize("one", runtime=runtime))
        runtime.start.assert_not_called()

    def test_passes_the_full_transcript_and_validates_the_result(self):
        question = VoiceQuestion("a" * 32, "b" * 32, SESSION, "Which summary style?", ("concise", "detailed"))
        runtime = Mock(spec=CodexRuntime)
        transcript = "Keep it concise."

        def classify(role, prompt, workdir, *, schema, ephemeral):
            self.assertEqual(role, "voice classifier")
            self.assertTrue(ephemeral)
            self.assertEqual(schema.parent, workdir)
            self.assertEqual(json.loads(schema.read_text())["properties"]["choice"]["enum"],
                             ["concise", "detailed", None])
            self.assertIn(json.dumps(transcript), prompt)
            self.assertIn(json.dumps(question.text), prompt)
            return Mock(message='{"choice":"concise"}')

        runtime.start.side_effect = classify
        self.assertEqual(question.recognize(transcript, runtime=runtime), "concise")
        runtime.start.side_effect = None
        runtime.start.return_value.message = '{"choice":null}'
        self.assertIsNone(question.recognize("I haven't decided yet.", runtime=runtime))
        runtime.start.return_value.message = '{"choice":"unlisted"}'
        with self.assertRaisesRegex(RuntimeFailure, "unlisted choice"):
            question.recognize("I want something else.", runtime=runtime)

    def test_receipt_leaves_original_worker_blocked_until_explicit_confirmation(self):
        with tempfile.TemporaryDirectory(prefix="pa-voice-") as directory:
            root = Path(directory)
            config = Config(root)
            store = Store(root / "state.sqlite3")
            store.migrate()
            jobs = store.submit(DelegationRequest("Owner/Fixture", (1, 2), "", "voice-fixture"))["delegation"]["jobs"]
            job, other = jobs[0]["id"], jobs[1]["id"]
            store.update_job(job, "queued", "running", session_id=SESSION, base_sha="a" * 40)
            store.blocker(job, SESSION, {"question": "Which summary style?", "context": "Fixture",
                                         "options": ["concise", "detailed"], "recommendation": "concise",
                                         "consequence": "Worker waits"})
            identifier = store.latest_question(job)["id"]
            store.expose_question(identifier, "Which summary style should the worker use?")
            with ControlServer(config.socket_path, ControlAPI(config, store, FakeRuntime())) as server:
                thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
                thread.start()
                try:
                    question = read_question(config.socket_path, identifier)
                    self.assertIn("Option two: detailed.", question.prompt)
                    question.receipt(root, question.recognize("Two"))
                    with self.assertRaises(FileExistsError):
                        question.receipt(root, "concise")
                    receipt_path = root / "answer.json"
                    os.chmod(receipt_path, 0o644)
                    with self.assertRaises(ControlError):
                        VoiceReceipt.load(receipt_path)
                    os.chmod(receipt_path, 0o600)
                    receipt = VoiceReceipt.load(receipt_path)
                    with self.assertRaises(ControlError):
                        receipt.confirm(config.socket_path, "c" * 32, "detailed")
                    with self.assertRaises(ControlError):
                        receipt.confirm(config.socket_path, identifier, "concise")
                    self.assertEqual(store.job(job)["status"], "awaiting_clarification")
                    self.assertIsNone(store.question(identifier)["choice"])
                    self.assertTrue(receipt.confirm(config.socket_path, identifier, "detailed")["accepted"])
                    self.assertFalse(receipt.confirm(config.socket_path, identifier, "detailed")["accepted"])
                    self.assertEqual(store.job(job)["status"], "queued")
                    self.assertEqual(store.job(job)["session_id"], SESSION)
                    self.assertEqual(store.question(identifier)["choice"], "detailed")
                    self.assertIsNone(store.job(other)["session_id"])
                finally:
                    server.shutdown()
                    thread.join(timeout=2)
