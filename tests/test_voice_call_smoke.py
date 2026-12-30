import asyncio
import base64
import importlib.util
import io
import os
import sqlite3
import tempfile
import unittest
import wave
from contextlib import closing
from pathlib import Path
from unittest.mock import patch


if importlib.util.find_spec("aiohttp") is not None:
    from aiohttp import WSServerHandshakeError
    from aiohttp.test_utils import TestClient, TestServer
    from personal_agent.models import ControlError
    from personal_agent.voice_call_smoke import (
        MAX_PROMPT_PCM_BYTES, ROUTE_HEADER, Call, Settings, STREAM_AUTH_HEADER, make_prompt_wav, verify_public_media,
    )
    from personal_agent.telnyx_webhook import TelnyxWebhook


@unittest.skipUnless(importlib.util.find_spec("aiohttp"), "requires the voice-test optional dependencies")
class VoiceCallTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.config = Settings("1234", "+12025550123", "sip:developer@example.org",
                               "https://example.org/callback", base64.b64encode(bytes(32)).decode())

    def test_requires_private_config_and_normalizes_the_configured_sip_address(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "voice.toml"
            file.write_text('connection_id = "1234"\nfrom_number = "+12025550123"\n'
                            'sip_destination = "developer@example.org"\nwebhook_url = "https://example.org/callback"\n'
                            f'telnyx_public_key = "{self.config.public_key}"\n')
            os.chmod(file, 0o644)
            with self.assertRaises(ControlError):
                Settings.load(file)
            os.chmod(file, 0o600)
            self.assertEqual(Settings.load(file), self.config)

    def test_wraps_raw_prompt_in_finite_telephony_wave(self):
        # This prompt exceeds the previous 12-second cutoff.
        pcm = bytes(8000 * 2 * 15)
        with wave.open(io.BytesIO(make_prompt_wav(pcm))) as prompt:
            self.assertEqual((prompt.getnchannels(), prompt.getsampwidth(), prompt.getframerate()), (1, 2, 8000))
            self.assertEqual(prompt.getnframes(), 8000 * 15)
            self.assertEqual(prompt.readframes(prompt.getnframes()), pcm)
        for invalid in (b"", b"\x00", b"RIFF", bytes(MAX_PROMPT_PCM_BYTES + 2)):
            with self.subTest(invalid=invalid), self.assertRaises(ControlError):
                make_prompt_wav(invalid)

    async def test_callback_rejects_unsigned_and_deduplicates_authenticated_events(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE events (id TEXT PRIMARY KEY, call_id TEXT, event_type TEXT, occurred_at TEXT)")
            call = Call(self.config, TelnyxWebhook(self.config.public_key), db)
            call.call_control_id = "v3:fixture"
            event = {"data": {"id": "60271e19-7e7f-4bc6-a47f-4d32e4609450", "record_type": "event",
                              "event_type": "call.hangup", "occurred_at": "2026-12-28T11:00:00Z",
                              "payload": {"connection_id": "1234", "call_control_id": "v3:fixture",
                                          "hangup_cause": "call_rejected", "sip_hangup_cause": "403"}}}
            async with TestClient(TestServer(call.application())) as client:
                async with client.get("/callback") as hidden:
                    self.assertEqual(hidden.status, 404)
                    self.assertNotIn(ROUTE_HEADER, hidden.headers)
                async with client.get("/callback", headers={ROUTE_HEADER: call.route_check}) as ready:
                    self.assertEqual(ready.status, 204)
                    self.assertEqual(ready.headers[ROUTE_HEADER], call.route_check)
                async with client.post("/callback", json=event) as denied:
                    self.assertEqual(denied.status, 403)
                with patch.object(call.webhook, "authenticate"):
                    for _ in range(2):
                        async with client.post("/callback", json=event) as accepted:
                            self.assertEqual(accepted.status, 200)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
                self.assertTrue(call.hung_up.is_set())
                self.assertEqual(call.hangup_details["v3:fixture"],
                                 {"hangup_cause": "call_rejected", "sip_hangup_cause": "403"})

    async def test_accepts_only_correlated_inbound_media_on_the_signed_stream(self):
        with closing(sqlite3.connect(":memory:")) as db:
            call = Call(self.config, TelnyxWebhook(self.config.public_key), db)
            call.call_control_id = "v3:fixture"
            call.call_known.set()
            packet = {"event": "media", "stream_id": "fixture",
                      "media": {"track": "inbound", "payload": base64.b64encode(b"abc").decode()}}
            async with TestClient(TestServer(call.application())) as client:
                path = call.scope_path + "/media"
                with self.assertRaises(WSServerHandshakeError) as denied:
                    await client.ws_connect(path)
                self.assertEqual(denied.exception.status, 403)
                self.assertNotIn(ROUTE_HEADER, denied.exception.headers)
                with self.assertRaises(WSServerHandshakeError) as probe:
                    await client.ws_connect(path, headers={ROUTE_HEADER: call.route_check})
                self.assertEqual(probe.exception.status, 403)
                self.assertEqual(probe.exception.headers[ROUTE_HEADER], call.route_check)
                with patch.object(call.webhook, "authenticate") as authenticate:
                    async with client.ws_connect(path, headers={"telnyx-timestamp": "1798455600"}) as socket:
                        await socket.send_json({"event": "start", "stream_id": "fixture", "start": {
                            "call_control_id": "v3:fixture",
                            "media_format": {"encoding": "pcma", "sample_rate": "8000"},
                        }})
                        await socket.send_json({**packet, "stream_id": "wrong"})
                        await socket.send_json(packet)
                        await socket.send_json({"event": "stop"})
                        await asyncio.wait_for(call.media_done.wait(), timeout=2)
                    self.assertEqual(authenticate.call_args.args[0], call.stream_url.encode())
                self.assertEqual(call.audio, b"abc")
                self.assertEqual(call.stream_outcome, "received_audio")
                self.assertEqual(call.transcription_encoding, "alaw")
                self.assertEqual(call.offered_media_format, {"encoding": "PCMA", "sample_rate": 8000, "channels": 1})
                self.assertEqual(call.dial_request()["time_limit_secs"], 30)
                self.assertFalse(call.dial_request()["retry_on_timeout"])
                self.assertTrue(call.dial_request()["stream_establish_before_call_originate"])

    async def test_preflight_authenticates_fixture_and_checks_delivery(self):
        with closing(sqlite3.connect(":memory:")) as db:
            call = Call(self.config, TelnyxWebhook(self.config.public_key), db)
            async with TestClient(TestServer(call.application())) as client:
                endpoint = str(client.make_url(call.scope_path + "/media"))
                with self.assertRaises(WSServerHandshakeError):
                    await client.session.ws_connect(endpoint, headers={STREAM_AUTH_HEADER: "incorrect"})
                with patch.object(Call, "stream_url", endpoint):
                    await verify_public_media(client.session, call)
                self.assertEqual(bytes(call.audio), b"\xff")
