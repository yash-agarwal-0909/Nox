"""Send and collect explicitly confirmed clarification replies over Discord DMs."""

import hashlib
import http.client
import json
import os
import re
import sqlite3
import stat
import time
import tomllib
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from .adapters.codex import RuntimeFailure
from .api import request
from .commands import run_command
from .config import Config, ConfigError
from .contact_policy import SNOWFLAKE
from .models import ControlError, IDENTIFIER, ProviderRateLimit
from .voice_clarification import VoiceQuestion
from .sprite_connectors import DISCORD_PROVIDERS, GATEWAY_HOST, gateway_prefix

REPLY = re.compile(r"confirm ([1-6])", re.IGNORECASE | re.ASCII)
REPLY_WINDOW = 15 * 60
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
DISCORD_EPOCH_MS = 1420070400000


@dataclass(slots=True)
class Discord:
    recipient: str
    token: str | None = field(default=None, repr=False)
    connector: str = "discord"
    api_path: str = "/api/v10"
    application_public_key: str | None = None
    gateway_prefix: str = field(default="", init=False, repr=False)

    @classmethod
    def load(cls, path: Path, *, default_recipient: str | None = None) -> "Discord":
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as file:
                info = os.fstat(file.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                    raise ValueError("Discord config permissions")
                raw = file.read(4097)
                if len(raw) > 4096:
                    raise ValueError("Discord config size")
                data = tomllib.loads(raw.decode("utf-8"))
        except FileNotFoundError as exc:
            if default_recipient is not None:
                return cls(default_recipient)
            raise ConfigError("Provide recipient_id in an owner-only discord.toml") from exc
        except (OSError, ValueError) as exc:
            raise ConfigError("Provide valid owner-only Discord settings in discord.toml") from exc
        try:
            recipient = data.get("recipient_id", default_recipient)
            if data.keys() - {"recipient_id", "bot_token", "transport", "connector", "api_path", "application_public_key"} or not SNOWFLAKE.fullmatch(recipient):
                raise ValueError("Discord recipient")
            key = data.get("application_public_key")
            if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", key)):
                raise ValueError("Discord application public key")
            transport = data.get("transport", "connector")
            if transport == "direct":
                token = data.get("bot_token")
                if (not re.fullmatch(r"[A-Za-z0-9._-]{30,200}", token)
                        or {"connector", "api_path"} & data.keys()):
                    raise ValueError("Discord direct settings")
                return cls(recipient, token, application_public_key=key)
            connector = data.get("connector", "discord")
            api_path = data.get("api_path", "/api/v10")
            if (transport != "connector" or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,63}", connector)
                    or api_path not in ("", "/api/v10")):
                raise ValueError("Discord connector settings")
        except (ValueError, TypeError) as exc:
            raise ConfigError("Check recipient_id, transport, and Discord transport settings in discord.toml") from exc
        return cls(recipient, connector=connector, api_path=api_path, application_public_key=key)

    def discover_gateway(self) -> str:
        if self.gateway_prefix:
            return self.gateway_prefix
        try:
            result = run_command(["sprite-env", "connectors", "find", self.connector], timeout=10, max_output=65536)
            data = json.loads(result.stdout) if result.exit_code == 0 else {}
            if data.get("match") != "connected":
                raise ControlError("discord_connector_unavailable", "Grant this Sprite access to the Discord connector in Fly")
            gateway = data["connector"]["gateway_base_url"]
        except ControlError as exc:
            if exc.code == "discord_connector_unavailable":
                raise
            raise ControlError("discord_discovery_failed", "Could not discover the Discord connector on this Sprite") from exc
        except (AttributeError, KeyError, ValueError, TypeError, RecursionError) as exc:
            raise ControlError("discord_discovery_failed", "Discord connector discovery returned invalid data") from exc
        try:
            self.gateway_prefix = gateway_prefix(gateway, *DISCORD_PROVIDERS)
        except ValueError as exc:
            raise ControlError("invalid_discord_gateway", "Discord discovery must return a Sprite-internal HTTP gateway") from exc
        return self.gateway_prefix

    def call(self, verb: str, path: str, payload: dict | None = None) -> object:
        headers = {"User-Agent": "DiscordBot (https://github.com/YashIIT0909, 0.1)"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        if self.token is None:
            prefix = self.discover_gateway()
            connection = http.client.HTTPConnection(GATEWAY_HOST, timeout=10)
        else:
            prefix = ""
            connection = http.client.HTTPSConnection("discord.com", timeout=10)
            headers["Authorization"] = "Bot " + self.token
        try:
            connection.request(verb, prefix + self.api_path + path,
                               json.dumps(payload) if payload is not None else None, headers)
            with connection.getresponse() as response:
                if response.status == 429:
                    raise ProviderRateLimit("discord", response.getheader("Retry-After"))
                if response.status not in (200, 201):
                    raise ControlError("discord_api_rejected", f"Discord returned HTTP {response.status}")
                body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ControlError("discord_response_too_large", "Discord response exceeded its limit")
            return json.loads(body)
        except (OSError, ValueError, RecursionError, http.client.HTTPException) as exc:
            raise ControlError("discord_unavailable", "Could not read the Discord API response") from exc
        finally:
            connection.close()

    def open_dm(self) -> str:
        channel = self.call("POST", "/users/@me/channels", {"recipient_id": self.recipient})
        try:
            if (channel["type"] == 1 and SNOWFLAKE.fullmatch(channel["id"])
                    and any(user["id"] == self.recipient for user in channel["recipients"])):
                return channel["id"]
        except (KeyError, TypeError):
            pass
        raise ControlError("discord_recipient_mismatch", "Discord did not return the configured recipient's DM")

    def verify_text_channel(self, channel_id: str) -> None:
        if not SNOWFLAKE.fullmatch(channel_id):
            raise ControlError("discord_channel_mismatch", "Expected an approved Discord text channel ID")
        channel = self.call("GET", f"/channels/{channel_id}")
        if not isinstance(channel, dict) or channel.get("id") != channel_id or channel.get("type") != 0:
            raise ControlError("discord_channel_mismatch", "Discord did not return the approved server text channel")


def send(db: sqlite3.Connection, discord: Discord, config: Config, identifier: str, *,
         reply_window: int = REPLY_WINDOW, automatic: bool = False, channel_id: str | None = None,
         before_send=lambda: None) -> dict:
    previous = db.execute("SELECT message_id, recipient, channel FROM deliveries WHERE id = ?", (identifier,)).fetchone()
    if previous is not None:
        if previous["recipient"] != discord.recipient:
            raise ControlError("discord_recipient_mismatch", "The recipient no longer matches the original delivery")
        if channel_id is not None and previous["channel"] != channel_id:
            raise ControlError("discord_channel_mismatch", "The channel no longer matches the original delivery")
        return {"status": "already_sent" if previous["message_id"] else "delivery_uncertain",
                "message_id": previous["message_id"]}
    blocker = request(config.socket_path, {"op": "clarification", "clarification_id": identifier})
    if blocker["status"] != "awaiting_answer":
        raise ControlError("discord_question_not_pending", "The manager has no pending answer for this clarification")
    options = blocker["options"]
    lines = [f"Clarification {identifier}", " ".join(blocker["manager_question"].split()),
             *(f"{index}. {' '.join(option.split())}" for index, option in enumerate(options, 1)),
             ("Use Discord Reply on this message. Say which option you want or type confirm 1 for option 1."
              if automatic else "Use Discord Reply on this message and type confirm followed by the option number (example: confirm 1).")]
    if automatic:
        lines.append("Reply skip to stop automatic contact for this question.")
    lines.append(f"Your reply expires after {reply_window // 60} minutes.")
    if channel_id is not None:
        discord.verify_text_channel(channel_id)
        channel = channel_id
    else:
        channel = discord.open_dm()
    with db:
        inserted = db.execute(
            """INSERT OR IGNORE INTO deliveries (id, recipient, channel, job, session, options, expires)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (identifier, discord.recipient, channel, blocker["job_id"], blocker["session_id"],
             json.dumps(options), time.time() + reply_window),
        ).rowcount
    if not inserted:
        return {"status": "already_attempted"}
    before_send()
    message = discord.call("POST", f"/channels/{channel}/messages", {
        "content": "\n".join(lines), "allowed_mentions": {"parse": []},
        "nonce": uuid4().hex[:24], "enforce_nonce": True,
    })
    if (not isinstance(message, dict) or message.get("channel_id") != channel
            or not isinstance(message.get("id"), str) or not SNOWFLAKE.fullmatch(message["id"])):
        raise ControlError("discord_delivery_uncertain", "Discord did not return a matching message ID")
    with db:
        db.execute("UPDATE deliveries SET message_id = ? WHERE id = ?", (message["id"], identifier))
    return {"status": "sent", "message_id": message["id"]}


def find_reply(discord: Discord, delivery: sqlite3.Row, *, automatic: bool = False, interpret=None) -> tuple[str, str | None] | None:
    options = json.loads(delivery["options"])
    prompt_id = int(delivery["message_id"])
    before = None
    candidate = None
    prose = []

    def selected():
        if candidate is not None or interpret is None:
            return candidate
        for message_id, content in prose[:3]:
            if (choice := interpret(message_id, content)) is not None:
                return message_id, choice
        return None

    for _ in range(5):
        if not automatic and time.time() >= delivery["expires"]:
            return None
        cursor = f"&before={before}" if before else ""
        messages = discord.call("GET", f"/channels/{delivery['channel']}/messages?limit=100{cursor}")
        if not isinstance(messages, list) or any(
            not isinstance(message, dict) or not isinstance(message.get("id"), str)
            or not SNOWFLAKE.fullmatch(message["id"]) for message in messages
        ):
            raise ControlError("discord_response_invalid", "Discord did not return a message list")
        for message in messages:
            if int(message["id"]) <= prompt_id:
                return selected()
            author = message.get("author") or {}
            reference = message.get("message_reference") or {}
            if (not isinstance(author, dict) or not isinstance(reference, dict)
                    or message.get("type") != 19 or message.get("channel_id") != delivery["channel"]
                    or author.get("id") != delivery["recipient"] or author.get("bot") or message.get("webhook_id")
                    or reference.get("message_id") != delivery["message_id"]
                    or reference.get("channel_id") != delivery["channel"]):
                continue
            content = message.get("content")
            if not isinstance(content, str):
                continue
            content = content.strip()
            match = REPLY.fullmatch(content)
            posted_at = ((int(message["id"]) >> 22) + DISCORD_EPOCH_MS) / 1000
            if automatic and message.get("edited_timestamp") is not None:
                try:
                    edited = datetime.fromisoformat(message["edited_timestamp"])
                    if edited.tzinfo is None:
                        raise ValueError("missing edit time zone")
                    posted_at = max(posted_at, edited.timestamp())
                except (ValueError, TypeError, OverflowError) as exc:
                    raise ControlError("discord_response_invalid", "Discord returned an invalid edit timestamp") from exc
            if automatic and posted_at >= delivery["expires"]:
                continue
            if automatic and content.casefold() == "skip":
                candidate = message["id"], None
            elif match and (index := int(match[1])) <= len(options):
                candidate = message["id"], options[index - 1]
            elif interpret is not None and 0 < len(content) <= 2000:
                prose.append((message["id"], content))
        if len(messages) < 100:
            return selected()
        next_page = messages[-1]["id"]
        if before and int(next_page) >= int(before):
            raise ControlError("discord_response_invalid", "Discord returned overlapping message pages")
        before = next_page
    raise ControlError("discord_reply_search_limit", "Could not verify replies in the bounded Discord history search")


def interpret_answer(question: VoiceQuestion, content: str) -> str | None:
    try:
        return question.recognize(content)
    except RuntimeFailure as exc:
        raise ControlError("discord_interpretation_unavailable", "Could not interpret the Discord answer") from exc


def post_once(discord: Discord, channel: str, key: str, content: str, **fields) -> object:
    nonce = hashlib.sha256(key.encode()).hexdigest()[:24]
    return discord.call("POST", f"/channels/{channel}/messages", {
        "content": content, "allowed_mentions": {"parse": []},
        "nonce": nonce, "enforce_nonce": True, **fields,
    })


def submit_discord_answer(db: sqlite3.Connection, discord: Discord, config: Config,
                          delivery: sqlite3.Row, choice: str, *, notify: bool) -> dict:
    identifier = delivery["id"]
    if notify:
        blocker = request(config.socket_path, {"op": "clarification", "clarification_id": identifier})
        if blocker["status"] == "awaiting_answer" and (blocker["job_id"], blocker["session_id"]) == (
                delivery["job"], delivery["session"]):
            if not db.execute("SELECT 1 FROM resume_notices WHERE id = ?", (identifier,)).fetchone():
                post_once(discord, delivery["channel"], "resume:" + identifier, "the agent has resumed with the task")
                with db:
                    db.execute("INSERT OR IGNORE INTO resume_notices VALUES (?)", (identifier,))
    return request(config.socket_path, {
        "op": "answer", "clarification_id": identifier, "job_id": delivery["job"],
        "session_id": delivery["session"], "choice": choice, "confirmed": True,
    })


def deliveries_db(config: Config) -> sqlite3.Connection:
    info = config.state_dir.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ControlError("discord_state_not_private", "Discord state requires the owner-only agent state directory")
    db = sqlite3.connect(config.state_dir / "discord.sqlite3", timeout=0.5)
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS deliveries (
                id TEXT PRIMARY KEY, recipient TEXT NOT NULL, channel TEXT NOT NULL, job TEXT NOT NULL,
                session TEXT NOT NULL, options TEXT NOT NULL, expires REAL NOT NULL, message_id TEXT,
                reply_id TEXT, choice TEXT, applied INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS resume_notices (id TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS unmatched_replies (
                id TEXT PRIMARY KEY, clarification TEXT NOT NULL, digest TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS voice_reviews (
                id TEXT PRIMARY KEY, message_id TEXT NOT NULL, expires REAL NOT NULL,
                proposed TEXT, interaction_id TEXT, action TEXT, reply TEXT);
        """)
    except sqlite3.Error:
        db.close()
        raise
    return db


def receive(db: sqlite3.Connection, discord: Discord, config: Config, identifier: str, *,
            automatic: bool = False, channel_id: str | None = None) -> dict:
    lookup = "SELECT * FROM deliveries WHERE id = ?"
    delivery = db.execute(lookup, (identifier,)).fetchone()
    if delivery is None or delivery["message_id"] is None:
        raise ControlError("discord_delivery_missing", "No confirmed Discord delivery for this clarification")
    if delivery["recipient"] != discord.recipient:
        raise ControlError("discord_recipient_mismatch", "The recipient no longer matches the original delivery")
    if channel_id is not None and delivery["channel"] != channel_id:
        raise ControlError("discord_channel_mismatch", "The channel no longer matches the original delivery")
    if delivery["applied"]:
        return {"status": "already_confirmed", "choice": delivery["choice"]}
    if delivery["reply_id"] is None:
        poll_started = time.time()
        if not automatic and poll_started >= delivery["expires"]:
            return {"status": "expired"}
        interpret = None
        if automatic:
            def interpret(message_id, content):
                digest = hashlib.sha256(content.encode()).hexdigest()
                previous = db.execute("SELECT digest FROM unmatched_replies WHERE id = ?", (message_id,)).fetchone()
                if previous and previous["digest"] == digest:
                    return None
                blocker = request(config.socket_path, {"op": "clarification", "clarification_id": identifier})
                question = VoiceQuestion(identifier, delivery["job"], delivery["session"],
                                         blocker["manager_question"], tuple(json.loads(delivery["options"])))
                choice = interpret_answer(question, content)
                if choice is None:
                    with db:
                        db.execute("INSERT OR REPLACE INTO unmatched_replies VALUES (?, ?, ?)",
                                   (message_id, identifier, digest))
                return choice
        reply = find_reply(discord, delivery, automatic=automatic, interpret=interpret)
        if reply is None:
            return {"status": "awaiting_reply" if poll_started < delivery["expires"] else "expired"}
        with db:
            db.execute("""UPDATE deliveries SET reply_id = ?, choice = ? WHERE id = ? AND reply_id IS NULL
                          AND (? OR expires > ?)""", (*reply, identifier, automatic, time.time()))
        delivery = db.execute(lookup, (identifier,)).fetchone()
        if delivery["reply_id"] is None:
            return {"status": "expired"}
    if delivery["choice"] is None:
        return {"status": "declined"}
    answer = submit_discord_answer(db, discord, config, delivery, delivery["choice"], notify=automatic)
    with db:
        db.execute("UPDATE deliveries SET applied = 1 WHERE id = ?", (identifier,))
        db.execute("DELETE FROM unmatched_replies WHERE clarification = ?", (identifier,))
    return {"status": "confirmed" if answer["accepted"] else "already_confirmed", "choice": delivery["choice"]}


def discord_command(config: Config, settings: Path, identifier: str, *, sending: bool,
                    expected_recipient: str | None = None, expected_channel: str | None = None,
                    reply_window: int = REPLY_WINDOW,
                    before_send=lambda: None) -> dict:
    if not IDENTIFIER.fullmatch(identifier):
        raise ControlError("invalid_clarification", "Expected a valid clarification ID")
    discord = Discord.load(settings, default_recipient=config.contact.discord_recipient if config.contact else None)
    if expected_recipient is not None and discord.recipient != expected_recipient:
        raise ControlError("discord_recipient_mismatch", "Discord recipient differs from the approved contact policy")
    automatic = expected_recipient is not None
    if expected_channel is not None and (not automatic or config.contact is None
                                        or config.contact.discord_channel != expected_channel):
        raise ControlError("discord_channel_mismatch", "Discord channel differs from the approved contact policy")
    try:
        with closing(deliveries_db(config)) as db:
            if sending:
                return send(db, discord, config, identifier, reply_window=reply_window, automatic=automatic,
                            channel_id=expected_channel, before_send=before_send)
            return receive(db, discord, config, identifier, automatic=automatic, channel_id=expected_channel)
    except (OSError, sqlite3.Error) as exc:
        raise ControlError("discord_state_unavailable", "Could not access local Discord delivery state") from exc
