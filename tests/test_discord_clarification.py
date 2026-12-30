import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock, patch

from personal_agent.adapters.fake import FakeRuntime
from personal_agent.api import ControlAPI
from personal_agent.config import Config, ConfigError
from personal_agent.db import Store
from personal_agent.discord_clarification import Discord, discord_command
from personal_agent.commands import CommandResult
from personal_agent.models import ControlError, DelegationRequest, ProviderRateLimit


RECIPIENT = "100000000000000001"
CHANNEL = "100000000000000002"
MESSAGE = "100000000000000003"
SESSION = "2445b79e-4b74-4e77-972c-d0959d5808f1"


class DiscordClarificationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.settings = root / "discord.toml"
        self.settings.write_text(f'recipient_id = "{RECIPIENT}"\nbot_token = "{"a" * 40}"\n')
        self.settings.chmod(0o600)
        self.config = Config(root)
        self.store = Store(root / "state.sqlite3")
        self.store.migrate()
        jobs = self.store.submit(DelegationRequest("Owner/Fixture", (1, 2), "", "test-discord"))["delegation"]["jobs"]
        self.job, self.other = (job["id"] for job in jobs)
        for job in (self.job, self.other):
            self.store.update_job(job, "queued", "running", session_id=SESSION, base_sha="a" * 40)
            self.store.blocker(job, SESSION, {"question": "Which style?", "context": "Fixture",
                                              "options": ["concise", "detailed"], "recommendation": "concise",
                                              "consequence": "Worker waits"})
            self.store.expose_question(self.store.latest_question(job)["id"], "Which style?")
        self.identifier = self.store.latest_question(self.job)["id"]
        self.api = ControlAPI(self.config, self.store, FakeRuntime())
        patcher = patch("personal_agent.discord_clarification.request", side_effect=lambda _, payload: self.api.dispatch(payload))
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_discord(self, sending=False):
        return discord_command(self.config, self.settings, self.identifier, sending=sending)

    def reply(self, **changes):
        return {"id": "100000000000000010", "type": 19, "channel_id": CHANNEL, "author": {"id": RECIPIENT},
                "message_reference": {"message_id": MESSAGE, "channel_id": CHANNEL},
                "content": "confirm 2", **changes}

    def test_delivers_once_and_correlates_only_an_explicit_reply_from_the_owner(self):
        messages = [
            self.reply(author={"id": "100000000000000009"}),
            self.reply(message_reference={"message_id": "100000000000000005", "channel_id": CHANNEL}),
            self.reply(content="I think two"),
            self.reply(author={"id": RECIPIENT, "bot": True}),
        ]
        with patch.object(Discord, "call", side_effect=[
            {"id": CHANNEL, "type": 1, "recipients": [{"id": RECIPIENT}]},
            {"id": MESSAGE, "channel_id": CHANNEL}, messages, [self.reply()],
        ]) as call:
            self.assertEqual(self.run_discord(sending=True)["status"], "sent")
            self.assertEqual(self.run_discord(sending=True)["status"], "already_sent")
            self.assertEqual(self.run_discord()["status"], "awaiting_reply")
            self.assertEqual(self.store.job(self.job)["status"], "awaiting_clarification")
            self.assertEqual(self.run_discord(), {"status": "confirmed", "choice": "detailed"})
            self.assertEqual(self.run_discord()["status"], "already_confirmed")
            self.assertEqual(call.call_count, 4)
            self.assertEqual(call.call_args_list[1].args[2]["allowed_mentions"], {"parse": []})
        self.assertEqual(self.store.job(self.job)["status"], "queued")
        self.assertEqual(self.store.job(self.job)["session_id"], SESSION)
        self.assertIsNone(self.store.latest_question(self.other)["choice"])

    def test_timed_out_or_uncertain_deliveries_do_not_retry_automatically(self):
        with patch.object(Discord, "call", side_effect=[
            {"id": CHANNEL, "type": 1, "recipients": [{"id": RECIPIENT}]},
            {"id": MESSAGE, "channel_id": CHANNEL},
        ]) as call:
            self.run_discord(sending=True)
            with closing(sqlite3.connect(self.config.state_dir / "discord.sqlite3")) as db, db:
                db.execute("UPDATE deliveries SET expires = 0")
            self.assertEqual(self.run_discord()["status"], "expired")
            self.assertEqual(call.call_count, 2)
            self.assertIsNone(self.store.latest_question(self.job)["choice"])

        self.identifier = self.store.latest_question(self.other)["id"]
        with patch.object(Discord, "call", side_effect=[
            {"id": CHANNEL, "type": 1, "recipients": [{"id": RECIPIENT}]},
            ControlError("discord_unavailable", "uncertain outcome"),
        ]) as call:
            with self.assertRaises(ControlError):
                self.run_discord(sending=True)
            self.assertEqual(self.run_discord(sending=True)["status"], "delivery_uncertain")
            self.assertEqual(call.call_count, 2)

    def test_credentials_require_an_owner_only_regular_file(self):
        self.settings.chmod(0o644)
        with self.assertRaises(ConfigError):
            self.run_discord(sending=True)

    def test_connector_opens_dm_posts_message_and_reads_reply_without_bot_header(self):
        gateway = "http://sprite.internal/v1/gateway/discord/fixture-1"
        discovered = CommandResult(0, json.dumps({"match": "connected", "connector": {"gateway_base_url": gateway}}).encode())
        connection = MagicMock()
        replies = [{"id": CHANNEL, "type": 1, "recipients": [{"id": RECIPIENT}]},
                   {"id": MESSAGE, "channel_id": CHANNEL}, [self.reply()]]
        responses = []
        for body in replies:
            response = MagicMock(status=200)
            response.read.return_value = json.dumps(body).encode()
            response.__enter__.return_value = response
            responses.append(response)
        connection.getresponse.side_effect = responses
        with patch("personal_agent.discord_clarification.run_command", return_value=discovered) as find, \
             patch("personal_agent.discord_clarification.http.client.HTTPConnection", return_value=connection) as http, \
             patch("personal_agent.discord_clarification.http.client.HTTPSConnection") as direct:
            self.assertEqual(self.run_discord(sending=True)["status"], "sent")
            self.assertEqual(self.run_discord(), {"status": "confirmed", "choice": "detailed"})
        self.assertEqual(find.call_count, 2)
        self.assertEqual(find.call_args.args[0], ["sprite-env", "connectors", "find", "discord"])
        direct.assert_not_called()
        http.assert_called_with("sprite.internal", timeout=10)
        self.assertEqual([call.args[:2] for call in connection.request.call_args_list], [
            ("POST", "/v1/gateway/discord/fixture-1/api/v10/users/@me/channels"),
            ("POST", f"/v1/gateway/discord/fixture-1/api/v10/channels/{CHANNEL}/messages"),
            ("GET", f"/v1/gateway/discord/fixture-1/api/v10/channels/{CHANNEL}/messages?limit=100"),
        ])
        for call in connection.request.call_args_list:
            self.assertNotIn("Authorization", call.args[3])
        self.assertEqual(self.store.job(self.job)["session_id"], SESSION)

    def test_custom_connector_can_have_a_versioned_upstream_and_preserves_rate_limit(self):
        self.settings.write_text(f'recipient_id = "{RECIPIENT}"\nconnector = "discord-bot"\napi_path = ""\n')
        gateway = "http://sprite.internal/v1/gateway/custom_api/fixture"
        discovered = CommandResult(0, json.dumps({"match": "connected", "connector": {"gateway_base_url": gateway}}).encode())
        with patch("personal_agent.discord_clarification.run_command", return_value=discovered) as find, \
             patch("personal_agent.discord_clarification.http.client.HTTPConnection") as http:
            response = http.return_value.getresponse.return_value.__enter__.return_value
            response.status = 429
            response.getheader.return_value = "12.5"
            with self.assertRaises(ProviderRateLimit) as caught:
                Discord.load(self.settings).open_dm()
            self.assertEqual(caught.exception.retry_after, 12.5)
            self.assertEqual(http.return_value.request.call_args.args[1], "/v1/gateway/custom_api/fixture/users/@me/channels")
        self.assertEqual(find.call_args.args[0][-1], "discord-bot")

    def test_discovery_denial_or_invalid_gateway_never_uses_legacy_token(self):
        for discovery, code in (
            ({"match": "restricted"}, "discord_connector_unavailable"),
            ({"match": "connected", "connector": {"gateway_base_url": "http://external.test/v1/gateway/discord/x"}},
             "invalid_discord_gateway"),
            ({"match": "connected", "connector": {"gateway_base_url": "http://sprite.internal/v1/gateway/github/x"}},
             "invalid_discord_gateway"),
        ):
            with self.subTest(code=code), \
                 patch("personal_agent.discord_clarification.run_command",
                       return_value=CommandResult(0, json.dumps(discovery).encode())), \
                 patch("personal_agent.discord_clarification.http.client.HTTPConnection") as internal, \
                 patch("personal_agent.discord_clarification.http.client.HTTPSConnection") as direct:
                with self.assertRaises(ControlError) as caught:
                    Discord.load(self.settings).open_dm()
                self.assertEqual(caught.exception.code, code)
                internal.assert_not_called()
                direct.assert_not_called()
