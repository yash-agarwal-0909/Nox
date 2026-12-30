import base64
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from personal_agent.models import ControlError
from personal_agent.telnyx_webhook import MAX_WEBHOOK_BYTES, TelnyxWebhook


@unittest.skipUnless(shutil.which("openssl") and hasattr(os, "memfd_create"), "requires Linux and OpenSSL")
class TelnyxWebhookTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.key = self.root / "fixture-key.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "Ed25519", "-out", str(self.key)], check=True)
        public_key_der = subprocess.check_output(["openssl", "pkey", "-in", str(self.key), "-pubout", "-outform", "DER"])
        self.webhook = TelnyxWebhook(base64.b64encode(public_key_der[-32:]).decode())
        self.payload = {
            "data": {
                "id": "60271e19-7e7f-4bc6-a47f-4d32e4609450",
                "record_type": "event",
                "event_type": "call.answered",
                "occurred_at": "2026-12-28T11:00:00Z",
                "payload": {
                    "connection_id": "12345",
                    "call_control_id": "v3:fixture",
                    "client_state": "Zml4dHVyZQ==",
                    "from": "private fixture value",
                },
            },
        }
        self.timestamp = "1798455600"
        self.now = int(self.timestamp)

    def sign(self, body):
        message = self.root / "fixture-message"
        message.write_bytes(self.timestamp.encode() + b"|" + body)
        signature = subprocess.check_output(["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(self.key),
                                             "-in", str(message)])
        return base64.b64encode(signature).decode()

    def test_checks_raw_bytes_and_returns_only_call_correlation_fields(self):
        body = json.dumps(self.payload, indent=2).encode()
        signature = self.sign(body)
        event = self.webhook.parse(body, self.timestamp, signature, now=self.now)
        self.assertEqual(event.type, "call.answered")
        self.assertEqual(event.call_control_id, "v3:fixture")
        self.assertEqual(event.connection_id, "12345")
        self.assertEqual(event.client_state, "Zml4dHVyZQ==")
        self.assertNotIn("private fixture value", repr(event))
        with self.assertRaisesRegex(ControlError, "signature did not verify"):
            self.webhook.parse(body + b"\n", self.timestamp, signature, now=self.now)

    def test_rejects_expired_or_future_signatures_and_unbounded_bodies(self):
        body = json.dumps(self.payload).encode()
        signature = self.sign(body)
        for skew in (-301, 301):
            with self.subTest(skew=skew), self.assertRaisesRegex(ControlError, "replay window"):
                self.webhook.parse(body, self.timestamp, signature, now=self.now + skew)
        with self.assertRaisesRegex(ControlError, "too large"):
            self.webhook.parse(b"x" * (MAX_WEBHOOK_BYTES + 1), self.timestamp, signature, now=self.now)

    def test_rejects_missing_signature_and_signed_malformed_event(self):
        body = b'{"data":{"payload":"private fixture value"}}'
        with self.assertRaisesRegex(ControlError, "missing or malformed"):
            self.webhook.parse(body, self.timestamp, None, now=self.now)
        with self.assertRaisesRegex(ControlError, "Call Control v2 event") as error:
            self.webhook.parse(body, self.timestamp, self.sign(body), now=self.now)
        self.assertNotIn("private fixture value", str(error.exception))
