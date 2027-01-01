import json
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, time
from importlib.util import find_spec
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from nox.adapters.fake import FakeRuntime
from nox.api import ControlAPI
from nox.config import Config, ConfigError
from nox.contact_policy import ContactPolicy
from nox.db import Store
from nox.discord_clarification import DISCORD_EPOCH_MS, Discord
from nox.discord_interactions import interaction
from nox.models import ControlError, ProviderRateLimit
from nox.outreach import Outreach
from nox.supervisor import SpriteActivity
from nox.voice_clarification import VoiceQuestion, VoiceReceipt


REPO = "Owner/Fixture"
RECIPIENT = "100000000000000001"
CHANNEL = "100000000000000002"
SIP = "sip:fixture@example.test"
SESSION = "2445b79e-4b74-4e77-972c-d0959d5808f1"
BLOCKER = {"question": "Which style?", "context": "Fixture", "options": ["concise", "detailed"],
           "recommendation": "concise", "consequence": "Worker waits"}


def snowflake(timestamp):
    return str((int(timestamp * 1000) - DISCORD_EPOCH_MS) << 22)


requires_voice = unittest.skipUnless(find_spec("aiohttp"), "voice receiver dependency unavailable")


class OutreachTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.now = datetime(2026, 12, 29, 10, tzinfo=UTC).timestamp()
        self.policy = ContactPolicy.parse({"discord_recipient": RECIPIENT, "timezone": "UTC", "window_start": "09:00",
                                           "window_end": "18:00", "sip_destination": SIP, "reply_minutes": 2})
        self.config = Config(self.root, "codex", automatic=True, contact=self.policy, settings_dir=self.root)
        self.store = Store(self.root / "state.sqlite3")
        self.store.migrate()
        self.wake = Mock()
        self.api = ControlAPI(self.config, self.store, FakeRuntime(), wake=self.wake)
        self.activity = SpriteActivity(False, Event(), lambda: None)
        self.outreach = self.reopen()
        (self.root / "voice.toml").write_text(
            f'connection_id = "123"\nfrom_number = "+12025550123"\nsip_destination = "{SIP}"\n'
            'webhook_url = "https://example.test/voice"\ntelnyx_public_key = "fixture"\n',
        )
        for settings in self.root.glob("*.toml"):
            settings.chmod(0o600)
        for patcher in (
            patch("nox.discord_clarification.request", side_effect=self.dispatch),
            patch("nox.voice_clarification.request", side_effect=self.dispatch),
            patch("nox.discord_clarification.time", SimpleNamespace(time=lambda: self.now)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def dispatch(self, _, payload):
        return self.api.dispatch(payload)

    def reopen(self, config=None):
        return Outreach(config or self.config, Store(self.store.path), self.activity, clock=lambda: self.now)

    def delegation(self, key="fixture", *, mode="discord"):
        payload = {"op": "delegate", "repository": REPO, "issues": [1], "idempotency_key": key,
                   "constraints": "Please call about all changes", "policy": {"1": {"paths": ["x.py"], "test": ["true"]}}}
        if mode is not None:
            payload["contact"] = mode
        return payload

    def review(self, identifier):
        self.store.expose_question(identifier, BLOCKER["question"])
        with closing(self.store.connect()) as db, db:
            db.execute("UPDATE clarifications SET reviewed_at = ? WHERE id = ?", (self.now, identifier))

    def blocker(self, key="fixture", *, mode="discord", reviewed=True):
        job = self.api.dispatch(self.delegation(key, mode=mode))["delegation"]["jobs"][0]["id"]
        self.store.update_job(job, "queued", "running", session_id=SESSION, base_sha="a" * 40)
        self.store.blocker(job, SESSION, BLOCKER)
        identifier = self.store.latest_question(job)["id"]
        if reviewed:
            self.review(identifier)
        return job, identifier

    def outcome(self, identifier):
        return self.store.question(identifier)["contact_status"]

    def sent(self):
        return [{"id": CHANNEL, "type": 1, "recipients": [{"id": RECIPIENT}]},
                {"id": snowflake(self.now), "channel_id": CHANNEL}]

    def reply(self, message, timestamp, **changes):
        return {"id": snowflake(timestamp), "type": 19, "channel_id": CHANNEL, "author": {"id": RECIPIENT},
                "message_reference": {"message_id": message, "channel_id": CHANNEL}, "content": "confirm 2", **changes}

    def test_default_routes_and_explicit_override(self):
        cases = [
            (self.policy, None, "discord-then-voice"),
            (replace(self.policy, discord_channel=CHANNEL), None, "discord-channel-then-voice"),
            (replace(self.policy, discord_channel=CHANNEL, sip_destination=None), None, "discord-channel"),
            (replace(self.policy, sip_destination=None), None, "discord"),
            (None, None, "local"),
            (replace(self.policy, default_mode="local"), None, "local"),
            (self.policy, "local", "local"),
        ]
        for index, (policy, override, mode) in enumerate(cases):
            with self.subTest(mode=mode, override=override):
                config = replace(self.config, contact=policy)
                api = ControlAPI(config, self.store, FakeRuntime())
                result = api.dispatch(self.delegation(f"default-{index}", mode=override))
                with closing(self.store.connect()) as db:
                    saved = db.execute("SELECT contact_approval FROM delegations WHERE id = ?",
                                       (result["delegation"]["id"],)).fetchone()[0]
                self.assertEqual(json.loads(saved) if saved else None,
                                 policy.approval(mode) if mode != "local" else None)

    def test_omitted_contact_on_retry_preserves_original_route(self):
        request = self.delegation(mode=None)
        original = self.api.dispatch(request)["delegation"]["id"]
        changed = replace(self.config, contact=replace(self.policy, default_mode="local"))
        retry = ControlAPI(changed, self.store, FakeRuntime()).dispatch(request)
        self.assertFalse(retry["created"])
        self.assertEqual(retry["delegation"]["id"], original)
        with closing(self.store.connect()) as db:
            saved = db.execute("SELECT contact_approval FROM delegations WHERE id = ?", (original,)).fetchone()[0]
        self.assertEqual(json.loads(saved)["mode"], "discord-then-voice")

    def test_detects_only_manager_assessed_opted_in_questions_and_collects_after_restart(self):
        active, identifier = self.blocker(reviewed=False)
        local, other = self.blocker("local", mode="local")
        dm, sent = self.sent()
        invalid = self.reply(sent["id"], self.now + 4, message_reference={})
        confirmed = self.reply(sent["id"], self.now + 5)
        with patch.object(Discord, "call", side_effect=[dm, sent, [invalid], [confirmed], sent]) as request:
            self.assertFalse(self.outreach.process())
            request.assert_not_called()
            self.review(identifier)
            self.assertTrue(self.outreach.process())
            self.assertEqual(self.outcome(identifier), "discord_awaiting_reply")
            self.now += 6
            self.assertTrue(self.reopen().process())
            self.assertFalse(self.reopen().process())
            self.assertEqual(request.call_count, 5)
            body = request.call_args_list[1].args[2]
            self.assertEqual(body["allowed_mentions"], {"parse": []})
            self.assertNotIn("Please call", body["content"])
        self.assertEqual(self.store.job(active)["session_id"], SESSION)
        self.assertEqual(self.store.job(active)["status"], "queued")
        self.assertEqual(self.store.question(identifier)["choice"], "detailed")
        self.assertEqual(self.store.job(local)["status"], "awaiting_clarification")
        self.assertIsNone(self.outcome(other))
        self.assertEqual(self.wake.call_count, 3)

    def test_posts_to_the_approved_server_channel_and_accepts_only_a_linked_owner_reply(self):
        config = replace(self.config, contact=replace(self.policy, discord_channel=CHANNEL))
        self.api = ControlAPI(config, self.store, FakeRuntime(), wake=self.wake)
        outreach = self.reopen(config)
        job, identifier = self.blocker(mode="discord-channel")
        sent = {"id": snowflake(self.now), "channel_id": CHANNEL}
        other_user = self.reply(sent["id"], self.now + 6, author={"id": "100000000000000009"})
        wrong_channel = self.reply(sent["id"], self.now + 5, channel_id="100000000000000008")
        owner_reply = self.reply(sent["id"], self.now + 4)
        with patch.object(Discord, "call", side_effect=[
            {"id": CHANNEL, "type": 0}, sent, [other_user, wrong_channel], [owner_reply], sent,
        ]) as discord:
            self.assertTrue(outreach.process())
            self.assertEqual(self.outcome(identifier), "discord_awaiting_reply")
            self.now += 7
            self.assertTrue(outreach.process())
            self.assertIsNone(self.store.question(identifier)["choice"])
            self.assertFalse(outreach.process())
        self.assertEqual([request.args[:2] for request in discord.call_args_list], [
            ("GET", f"/channels/{CHANNEL}"), ("POST", f"/channels/{CHANNEL}/messages"),
            ("GET", f"/channels/{CHANNEL}/messages?limit=100"),
            ("GET", f"/channels/{CHANNEL}/messages?limit=100"),
            ("POST", f"/channels/{CHANNEL}/messages"),
        ])
        self.assertEqual(discord.call_args_list[1].args[2]["allowed_mentions"], {"parse": []})
        self.assertEqual(self.store.question(identifier)["choice"], "detailed")
        self.assertEqual(self.store.job(job)["session_id"], SESSION)

    def test_automatic_natural_language_reply_posts_notice_before_queueing(self):
        job, identifier = self.blocker(mode="discord-then-voice")
        dm, sent = self.sent()
        prose = "I would want the agent to go ahead with the second choice"
        reply = self.reply(sent["id"], self.now + 1, content=prose)

        def notice(verb, path, payload):
            self.assertEqual(payload["content"], "the agent has resumed with the task")
            self.assertEqual(self.store.job(job)["status"], "awaiting_clarification")
            return sent

        unclear = self.reply(sent["id"], self.now + 1, content="I don't know yet")
        reply["id"] = snowflake(self.now + 3)
        responses = iter([dm, sent, [unclear], [unclear], [reply, unclear]])

        def route(*args):
            if args[0] == "POST" and len(args) == 3 and args[2].get("content") == "the agent has resumed with the task":
                return notice(*args)
            return next(responses)

        with patch.object(VoiceQuestion, "recognize", side_effect=[None, "detailed"]) as classify, \
             patch.object(Discord, "call", side_effect=route):
            self.assertTrue(self.outreach.process())
            self.now += 2
            self.assertTrue(self.outreach.process())
            self.assertTrue(self.outreach.process())
            self.assertIsNone(self.store.question(identifier)["choice"])
            self.now += 2
            self.assertFalse(self.outreach.process())
            self.assertEqual(classify.call_args_list, [call("I don't know yet"), call(prose)])
        self.assertEqual(self.store.question(identifier)["choice"], "detailed")
        self.assertEqual(self.store.job(job)["status"], "queued")

    @requires_voice
    def test_phone_review_yes_queues_the_original_session(self):
        self.run_phone_review("yes", "detailed")

    @requires_voice
    def test_phone_review_other_interprets_text_and_queues_the_original_session(self):
        self.run_phone_review("other", "concise")

    def run_phone_review(self, action, final_choice):
        job, identifier = self.blocker(action, mode=None)
        dm, sent = self.sent()
        review_message = {"id": snowflake(self.now + 125), "channel_id": CHANNEL}
        self.outreach.interactions_enabled = True

        def call_receiver(settings, state, port, dial, preference, question, *, before_dial, literal_only):
            self.assertFalse(literal_only)
            before_dial()
            state.mkdir(mode=0o700)
            question.receipt(state, "detailed")
            return {"confirmation_pending": True}

        with patch.object(Discord, "call", side_effect=[dm, sent, [], review_message]) as discord, \
             patch("nox.voice_receiver.run_receiver", side_effect=call_receiver):
            self.assertTrue(self.outreach.process())
            self.now += 126
            self.assertTrue(self.outreach.process())
            body = discord.call_args.args[2]
            self.assertIn("Which style?", body["content"])
            self.assertIn("detailed", body["content"])
            self.assertEqual([b["label"] for b in body["components"][0]["components"]], ["YES", "Other"])

        payload = {"id": snowflake(self.now), "type": 3, "channel_id": CHANNEL,
                   "message": {"id": review_message["id"]}, "user": {"id": RECIPIENT},
                   "data": {"custom_id": f"nox:{action}:{identifier}"}}
        with patch("nox.discord_interactions.time", SimpleNamespace(time=lambda: self.now)):
            wrong_user = dict(payload, user={"id": "100000000000000009"})
            self.assertIn("unavailable", interaction(self.config, wrong_user, RECIPIENT)["data"]["content"])
            response = interaction(self.config, payload, RECIPIENT)
            if action == "other":
                self.assertEqual(response["type"], 9)
                payload["id"] = snowflake(self.now + 1)
                payload["type"] = 5
                payload["data"] = {"custom_id": response["data"]["custom_id"],
                                   "components": [{"component": {"custom_id": "answer",
                                                                 "value": "I'd go with the first choice"}}]}
                response = interaction(self.config, payload, RECIPIENT)
            self.assertEqual(response["data"]["content"], "Answer received.")

        def notice(verb, path, payload):
            self.assertEqual(payload["content"], "the agent has resumed with the task")
            self.assertEqual(self.store.job(job)["status"], "awaiting_clarification")
            return review_message

        with patch.object(Discord, "call", side_effect=notice) as discord, \
             patch.object(VoiceQuestion, "recognize", return_value=final_choice) as classify:
            self.assertFalse(self.outreach.process())
            self.assertFalse(self.outreach.process())
            discord.assert_called_once()
            self.assertEqual(classify.call_count, int(action == "other"))
        self.assertEqual(self.store.question(identifier)["choice"], final_choice)
        self.assertEqual(self.store.job(job)["session_id"], SESSION)
        self.assertEqual(self.store.job(job)["status"], "queued")

    def test_server_contact_requires_approval_and_cannot_redirect_after_a_channel_change(self):
        with self.assertRaisesRegex(ControlError, "no owner approval"):
            self.blocker(mode="discord-channel")
        initial = replace(self.config, contact=replace(self.policy, discord_channel=CHANNEL))
        self.api = ControlAPI(initial, self.store, FakeRuntime(), wake=self.wake)
        job, identifier = self.blocker(mode="discord-channel")
        config = replace(initial, contact=replace(initial.contact, discord_channel="100000000000000008"))
        with patch.object(Discord, "call") as discord:
            self.assertFalse(self.reopen(config).process())
            discord.assert_not_called()
        self.assertEqual(self.outcome(identifier), "contact_scope_changed")
        self.assertEqual(self.store.job(job)["status"], "awaiting_clarification")

    def test_server_voice_fallback_requires_both_destinations(self):
        mode = "discord-channel-then-voice"
        for policy in (self.policy, replace(self.policy, discord_channel=CHANNEL, sip_destination=None)):
            with self.subTest(policy=policy):
                config = replace(self.config, contact=policy)
                self.api = ControlAPI(config, self.store, FakeRuntime(), wake=self.wake)
                with self.assertRaisesRegex(ControlError, "no owner approval"):
                    self.blocker(mode=mode)

    @requires_voice
    def test_server_voice_fallback_calls_once_after_confirmed_delivery_expires(self):
        mode = "discord-channel-then-voice"
        config = replace(self.config, contact=replace(self.policy, discord_channel=CHANNEL))
        voice = config.settings_dir / "voice.toml"
        with voice.open("a") as settings:
            settings.write("\nreceiver_port = 8082\n")
        self.api = ControlAPI(config, self.store, FakeRuntime(), wake=self.wake)
        outreach = self.reopen(config)
        job, identifier = self.blocker(mode=mode)
        with closing(self.store.connect()) as db:
            saved = db.execute("SELECT contact_approval FROM delegations").fetchone()[0]
        self.assertEqual(json.loads(saved), {"mode": mode, "discord": RECIPIENT, "discord_channel": CHANNEL, "voice": SIP})

        def capture(settings, state, port, dial, preference, question, *, before_dial, literal_only):
            self.assertEqual(settings.destination, SIP)
            self.assertEqual(port, 8082)
            self.assertEqual((question.job_id, question.session_id), (job, SESSION))
            self.assertTrue(dial and literal_only)
            before_dial()
            state.mkdir(mode=0o700)
            question.receipt(state, "detailed")
            return {"confirmation_pending": True}

        sent = {"id": snowflake(self.now), "channel_id": CHANNEL}
        with patch.object(Discord, "call", side_effect=[{"id": CHANNEL, "type": 0}, sent, [], []]) as discord, \
             patch("nox.voice_receiver.run_receiver", side_effect=capture) as dial:
            self.assertTrue(outreach.process())
            self.now += 119
            self.assertTrue(self.reopen(config).process())
            dial.assert_not_called()
            self.now += 2
            self.assertFalse(self.reopen(config).process())
            self.assertFalse(self.reopen(config).process())
            dial.assert_called_once()
        self.assertEqual([call.args[:2] for call in discord.call_args_list], [
            ("GET", f"/channels/{CHANNEL}"), ("POST", f"/channels/{CHANNEL}/messages"),
            ("GET", f"/channels/{CHANNEL}/messages?limit=100"),
            ("GET", f"/channels/{CHANNEL}/messages?limit=100"),
        ])
        self.assertEqual(self.outcome(identifier), "voice_confirmation_pending")
        self.assertEqual(self.store.job(job)["status"], "awaiting_clarification")
        receipt = VoiceReceipt.load(self.root / "contact-voice" / identifier / "answer.json")
        self.assertEqual(receipt.choice, "detailed")

    @requires_voice
    def test_server_voice_fallback_honors_a_linked_skip_after_the_window(self):
        config = replace(self.config, contact=replace(self.policy, discord_channel=CHANNEL))
        self.api = ControlAPI(config, self.store, FakeRuntime(), wake=self.wake)
        job, identifier = self.blocker(mode="discord-channel-then-voice")
        sent = {"id": snowflake(self.now), "channel_id": CHANNEL}
        skip = self.reply(sent["id"], self.now + 10, content="skip")
        with patch.object(Discord, "call", side_effect=[{"id": CHANNEL, "type": 0}, sent, [skip]]), \
             patch("nox.voice_receiver.run_receiver") as dial:
            self.reopen(config).process()
            self.now += 121
            self.reopen(config).process()
            dial.assert_not_called()
        self.assertEqual(self.outcome(identifier), "discord_declined")
        self.assertEqual(self.store.job(job)["status"], "awaiting_clarification")

    @requires_voice
    def test_ignores_late_replies_and_leaves_voice_choice_for_explicit_confirmation(self):
        job, identifier = self.blocker(mode="discord-then-voice")
        dm, sent = self.sent()
        late = self.reply(sent["id"], self.now + 125)

        def capture(settings, state, port, dial, preference, question, *, before_dial, literal_only):
            self.assertEqual(settings.destination, SIP)
            self.assertEqual(question.session_id, SESSION)
            self.assertEqual(question.job_id, job)
            self.assertTrue(literal_only)
            self.assertEqual(question.recognize("option two", literal_only=literal_only), "detailed")
            self.assertIsNone(question.recognize("maybe detailed", literal_only=literal_only))
            before_dial()
            state.mkdir(mode=0o700)
            question.receipt(state, "detailed")
            return {"confirmation_pending": True}

        with patch.object(Discord, "call", side_effect=[dm, sent, [late]]) as request, \
             patch("nox.voice_receiver.run_receiver", side_effect=capture) as dial:
            self.outreach.process()
            self.now += 126
            self.reopen().process()
            self.reopen().process()
            dial.assert_called_once()
            self.assertEqual(request.call_count, 3)
        self.assertEqual(self.outcome(identifier), "voice_confirmation_pending")
        self.assertEqual(self.store.job(job)["status"], "awaiting_clarification")
        receipt = VoiceReceipt.load(self.root / "contact-voice" / identifier / "answer.json")
        receipt.confirm(self.config.socket_path, identifier, "detailed")
        self.assertEqual(self.store.job(job)["status"], "queued")

    @requires_voice
    def test_recovers_an_on_time_reply_after_expiry_without_calling(self):
        job, identifier = self.blocker(mode="discord-then-voice")
        dm, sent = self.sent()
        reply = self.reply(sent["id"], self.now + 119)
        with patch.object(Discord, "call", side_effect=[dm, sent, [reply], sent]), \
             patch("nox.voice_receiver.run_receiver") as dial:
            self.outreach.process()
            self.now += 121
            self.reopen().process()
            dial.assert_not_called()
        self.assertEqual(self.store.question(identifier)["choice"], "detailed")
        self.assertEqual(self.store.job(job)["status"], "queued")

    @requires_voice
    def test_explicit_skip_disables_fallback_without_answering_the_question(self):
        job, identifier = self.blocker(mode="discord-then-voice")
        dm, sent = self.sent()
        skip = self.reply(sent["id"], self.now + 10, content="skip")
        with patch.object(Discord, "call", side_effect=[dm, sent, [skip]]) as request, \
             patch("nox.voice_receiver.run_receiver") as dial:
            self.outreach.process()
            self.now += 121
            self.reopen().process()
            self.reopen().process()
            dial.assert_not_called()
            self.assertEqual(request.call_count, 3)
        self.assertEqual(self.outcome(identifier), "discord_declined")
        self.assertEqual(self.store.job(job)["status"], "awaiting_clarification")

    @requires_voice
    def test_uncertain_deliveries_and_interrupted_attempts_never_redial_or_resend(self):
        _, identifier = self.blocker(mode="discord-then-voice")
        dm, _ = self.sent()
        with patch.object(Discord, "call", side_effect=[dm, ControlError("discord_unavailable", "uncertain")]) as request, \
             patch("nox.voice_receiver.run_receiver") as dial:
            self.outreach.process()
            self.now += 300
            self.reopen().process()
            self.assertEqual(request.call_count, 2)
            dial.assert_not_called()
        self.assertEqual(self.outcome(identifier), "discord_unavailable")
        _, interrupted = self.blocker("interrupted", mode="discord-then-voice")
        row = self.outreach.pending()[0]
        self.assertIsNone(self.outreach.reserve(row, "voice"))
        with patch.object(Discord, "call") as request, patch("nox.voice_receiver.run_receiver") as dial:
            self.reopen().process()
            request.assert_not_called()
            dial.assert_not_called()
        self.assertEqual(self.outcome(interrupted), "voice_delivery_uncertain")

    @requires_voice
    def test_defers_during_quiet_hours_and_rechecks_allowlisted_destination(self):
        self.now -= 3600 * 2
        _, identifier = self.blocker(mode="discord-then-voice")
        with patch.object(Discord, "call") as request:
            self.outreach.process()
            request.assert_not_called()
        self.assertEqual(self.outcome(identifier), "discord_quiet_hours")
        self.now += 3600
        with patch.object(Discord, "call", side_effect=[*self.sent(), []]), \
             patch("nox.voice_receiver.run_receiver") as dial:
            self.outreach.process()
            settings = self.root / "voice.toml"
            settings.write_text(settings.read_text().replace(SIP, "sip:other@example.test"))
            self.now += 121
            self.outreach.process()
            dial.assert_not_called()
        self.assertEqual(self.outcome(identifier), "voice_recipient_mismatch")

    @requires_voice
    def test_voice_defers_at_window_close_and_respects_the_persisted_call_budget(self):
        self.now = datetime(2026, 12, 29, 10, 59, tzinfo=UTC).timestamp()
        config = replace(self.config, contact=replace(self.policy, window_end=time(11)))
        _, first = self.blocker(mode="discord-then-voice")
        with patch.object(Discord, "call", side_effect=[*self.sent(), []]) as request, \
             patch("nox.voice_receiver.run_receiver", return_value={}) as dial:
            self.reopen(config).process()
            self.now += 121
            self.reopen(config).process()
            self.assertEqual(self.outcome(first), "voice_quiet_hours")
            dial.assert_not_called()
            self.now = datetime(2026, 12, 30, 9, tzinfo=UTC).timestamp()
            self.reopen(config).process()
            self.assertEqual(self.outcome(first), "voice_unresolved")
            dial.assert_called_once()
            self.assertEqual(request.call_count, 3)
        _, second = self.blocker("second", mode="discord-then-voice")
        with patch.object(Discord, "call", side_effect=[*self.sent(), []]), \
             patch("nox.voice_receiver.run_receiver") as dial:
            self.reopen(config).process()
            self.now += 121
            self.reopen(config).process()
            self.assertEqual(self.outcome(second), "voice_daily_limit")
            dial.assert_not_called()

    def test_recipient_changes_cannot_redirect_an_existing_delegation(self):
        _, identifier = self.blocker()
        changed = replace(self.config, contact=replace(self.policy, discord_recipient="100000000000000009"))
        with patch.object(Discord, "call") as request:
            self.reopen(changed).process()
            request.assert_not_called()
        self.assertEqual(self.outcome(identifier), "contact_scope_changed")
        self.assertNotIn(RECIPIENT, str(self.store.delegations()))
        changed_mode = self.delegation(mode="discord-then-voice")
        with self.assertRaisesRegex(ControlError, "different request"):
            self.api.dispatch(changed_mode)

    def test_rechecks_pending_status_after_opening_dm(self):
        job, identifier = self.blocker(mode="discord-then-voice")
        dm, _ = self.sent()

        def open_dm(*_):
            self.store.answer(identifier, job, SESSION, "concise")
            return dm

        with patch.object(Discord, "call", side_effect=open_dm) as request:
            self.outreach.process()
            request.assert_called_once()
        self.assertEqual(self.outcome(identifier), "contact_no_longer_pending")

    def test_enforces_cooldown_daily_budget_and_one_message_per_job_across_restart(self):
        job, first = self.blocker()
        _, second = self.blocker("second")
        _, third = self.blocker("third")
        config = replace(self.config, contact=replace(self.policy, messages_per_day=2))
        with patch.object(Discord, "call", side_effect=[*self.sent(), []]):
            self.reopen(config).process()
            self.now += 121
            self.reopen(config).process()
        self.assertEqual(self.outcome(second), "discord_cooldown")
        self.now += 900
        with patch.object(Discord, "call", side_effect=self.sent()):
            self.reopen(config).process()
        self.assertEqual(self.outcome(third), "discord_daily_limit")
        self.store.answer(first, job, SESSION, "concise")
        self.store.manager_confirm_answer(first, "concise")
        self.store.update_job(job, "queued", "running")
        self.store.blocker(job, SESSION, BLOCKER)
        again = self.store.latest_question(job)["id"]
        self.review(again)
        with patch.object(Discord, "call", return_value=[]):
            self.reopen(config).process()
        self.assertEqual(self.outcome(again), "discord_job_limit")

    def test_honors_provider_retry_after_across_restart_without_retrying_the_send(self):
        _, first = self.blocker()
        _, second = self.blocker("next")
        with patch.object(Discord, "call", side_effect=ProviderRateLimit("discord", "1200")) as request:
            self.outreach.process()
            self.now += 901
            self.reopen().process()
            request.assert_called_once()
        self.assertEqual(self.outcome(first), "discord_rate_limited")
        self.assertEqual(self.outcome(second), "discord_rate_limited")
        self.now += 300
        with patch.object(Discord, "call", side_effect=self.sent()) as request:
            self.reopen().process()
            self.assertEqual(request.call_count, 2)
        self.assertEqual(self.outcome(second), "discord_awaiting_reply")


class ContactConfigurationTests(unittest.TestCase):
    def test_all_day_requires_explicit_approval_and_keeps_daily_limits(self):
        fields = {"discord_recipient": RECIPIENT, "timezone": "Asia/Kolkata"}
        with self.assertRaisesRegex(ValueError, "window_start and window_end"):
            ContactPolicy.parse(fields)
        with self.assertRaisesRegex(ValueError, "all_day must be a boolean"):
            ContactPolicy.parse({**fields, "all_day": "true"})
        with self.assertRaisesRegex(ValueError, "either all_day"):
            ContactPolicy.parse({**fields, "all_day": True, "window_start": "09:00", "window_end": "20:00"})
        with self.assertRaisesRegex(ValueError, "boundaries must differ"):
            ContactPolicy.parse({**fields, "window_start": "00:00", "window_end": "00:00"})
        policy = ContactPolicy.parse({**fields, "all_day": True})
        self.assertTrue(policy.permits_time(datetime(2026, 12, 29, 18, 30, tzinfo=UTC).timestamp()))
        self.assertTrue(policy.permits_time(datetime(2026, 12, 29, 18, 29, tzinfo=UTC).timestamp()))
        self.assertEqual((policy.messages_per_day, policy.cooldown_minutes), (3, 15))

    def test_requires_an_owner_only_profile_and_supports_an_overnight_window(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text(f'runtime = "codex"\nautomatic = true\n[contact]\ndiscord_recipient = "{RECIPIENT}"\n'
                            'timezone = "Asia/Kolkata"\nwindow_start = "22:00"\nwindow_end = "06:00"\n')
            path.chmod(0o644)
            with self.assertRaisesRegex(ConfigError, "owner-only"):
                Config.load(path)
            path.chmod(0o600)
            policy = Config.load(path).contact
            self.assertTrue(policy.permits_time(datetime(2026, 12, 29, 17, tzinfo=UTC).timestamp()))
            self.assertTrue(policy.permits_time(datetime(2026, 12, 30, 0, tzinfo=UTC).timestamp()))
            self.assertFalse(policy.permits_time(datetime(2026, 12, 30, 0, 30, tzinfo=UTC).timestamp()))
            path.write_text(path.read_text() + "messages_per_day = true\n")
            with self.assertRaisesRegex(ConfigError, "messages_per_day"):
                Config.load(path)

    def test_overlapping_lease_consumers_do_not_release_each_others_lease(self):
        activity = SpriteActivity(True, Event(), lambda: None)
        with patch("nox.supervisor.lease_command") as command:
            with activity.hold():
                with activity.hold():
                    command.assert_called_once_with("--for", "10m")
                command.assert_called_once_with("--for", "10m")
            self.assertEqual(command.call_args_list, [call("--for", "10m"), call("--release")])
