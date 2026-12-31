"""Receive signed Discord button and modal events for automatic phone calls."""

import json
import re
import sqlite3
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from .contact_policy import SNOWFLAKE
from .discord_clarification import deliveries_db, interpret_answer, post_once, submit_discord_answer
from .models import ControlError
from .telnyx_webhook import ED25519_PUBLIC_KEY_PREFIX, MAX_WEBHOOK_BYTES, verify_ed25519
from .voice_clarification import VoiceReceipt, read_question


PATH = "/discord/interactions"
PORT = 8081
CUSTOM_ID = re.compile(r"nox:(yes|other|reply):([0-9a-f]{32})")


def feedback(content):
    return {"type": 4, "data": {"content": content, "flags": 64}}


def interaction(config, payload, recipient):
    if payload.get("type") == 1:
        return {"type": 1}
    data = payload["data"]
    match = CUSTOM_ID.fullmatch(data["custom_id"])
    if match is None:
        return feedback("This clarification is unavailable.")
    action, identifier = match.groups()
    user = (payload.get("member") or {}).get("user") or payload.get("user") or {}
    channel = (payload.get("channel") or {}).get("id") or payload.get("channel_id")
    message = (payload.get("message") or {}).get("id")
    event = payload["id"]
    if user.get("id") != recipient or not SNOWFLAKE.fullmatch(event):
        return feedback("This clarification is unavailable.")
    with closing(deliveries_db(config)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT v.*, d.recipient, d.channel FROM voice_reviews v
                            JOIN deliveries d ON d.id = v.id WHERE v.id = ?""", (identifier,)).fetchone()
        if (row is None or row["recipient"] != recipient or row["channel"] != channel
                or row["message_id"] != message or time.time() >= row["expires"]):
            return feedback("This clarification is unavailable or has expired.")
        if row["action"] == "closed":
            return feedback("This clarification has already been answered.")
        if row["reply"] is not None:
            return feedback("Your answer is already being processed.")
        if row["interaction_id"] and int(event) <= int(row["interaction_id"]):
            return feedback("This interaction was already handled.")
        if payload["type"] == 3 and action == "other":
            return {"type": 9, "data": {
                "custom_id": f"nox:reply:{identifier}", "title": "Answer the clarification",
                "components": [{"type": 18, "label": "Which option should the agent use?", "component": {
                    "type": 4, "custom_id": "answer", "style": 2, "required": True, "max_length": 1000,
                }}],
            }}
        if payload["type"] == 3 and action == "yes" and row["proposed"]:
            reply = row["proposed"]
        elif payload["type"] == 5 and action == "reply":
            field = data["components"][0]["component"]
            reply = field["value"].strip()
            if field["custom_id"] != "answer" or not 0 < len(reply) <= 1000:
                return feedback("Enter one of the listed choices.")
        else:
            return feedback("This clarification is unavailable.")
        db.execute("UPDATE voice_reviews SET interaction_id = ?, action = ?, reply = ? WHERE id = ?",
                   (event, action, reply, identifier))
    return feedback("Answer received.")


def start_receiver(config, public_key, recipient, wake):
    public_key_der = ED25519_PUBLIC_KEY_PREFIX + bytes.fromhex(public_key)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def end_headers(self):
            self.send_header("X-NOX-Discord-Callback", "1")
            super().end_headers()

        def do_POST(self):
            if self.path != PATH:
                self.send_error(404)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= MAX_WEBHOOK_BYTES:
                    self.send_error(400)
                    return
                self.connection.settimeout(2)
                raw = self.rfile.read(size)
                timestamp = self.headers.get("X-Signature-Timestamp", "")
                signed = self.headers.get("X-Signature-Ed25519", "")
                if (not re.fullmatch(r"[0-9]{1,12}", timestamp)
                        or abs(time.time() - int(timestamp)) > 300
                        or not re.fullmatch(r"[0-9a-fA-F]{128}", signed)
                        or not verify_ed25519(public_key_der, timestamp.encode("ascii") + raw, bytes.fromhex(signed))):
                    self.send_error(401)
                    return
                result = interaction(config, json.loads(raw), recipient)
            except (ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError, TimeoutError):
                self.send_error(400)
                return
            except (ControlError, sqlite3.Error, OSError):
                self.send_error(503)
                return
            body = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            wake()

    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    Thread(target=server.serve_forever, daemon=True, name="discord-interactions").start()
    return server


def review_voice(config, discord, identifier, state, *, approved_channel, deadline):
    question = read_question(config.socket_path, identifier)
    with closing(deliveries_db(config)) as db:
        delivery = db.execute("SELECT * FROM deliveries WHERE id = ?", (identifier,)).fetchone()
        if (delivery is None or not delivery["message_id"] or delivery["recipient"] != discord.recipient
                or (approved_channel is not None and delivery["channel"] != approved_channel)
                or (delivery["job"], delivery["session"]) != (question.job_id, question.session_id)):
            raise ControlError("discord_review_scope_mismatch", "Voice review does not match the original Discord delivery")
        channel = delivery["channel"]
        review = db.execute("SELECT * FROM voice_reviews WHERE id = ?", (identifier,)).fetchone()
        if review is None:
            proposal = None
            if (state / "answer.json").is_file():
                receipt = VoiceReceipt.load(state / "answer.json")
                if (receipt.clarification_id, receipt.job_id, receipt.session_id) != (
                        identifier, question.job_id, question.session_id) or receipt.choice not in question.options:
                    raise ControlError("discord_review_scope_mismatch", "Voice receipt does not match the clarification")
                proposal = receipt.choice
            text = [" ".join(question.text.split()),
                    f"I interpreted your phone reply as **{proposal}**." if proposal
                    else "I couldn’t identify a choice from your phone reply. Use Other to answer here.",
                    *(f"{i}. {' '.join(option.split())}" for i, option in enumerate(question.options, 1))]
            buttons = [
                {"type": 2, "style": 3, "label": "YES", "custom_id": f"nox:yes:{identifier}", "disabled": not proposal},
                {"type": 2, "style": 2, "label": "Other", "custom_id": f"nox:other:{identifier}"},
            ]
            sent = post_once(discord, channel, "voice:" + identifier, "\n".join(text),
                             components=[{"type": 1, "components": buttons}])
            if (not isinstance(sent, dict) or sent.get("channel_id") != channel
                    or not isinstance(sent.get("id"), str) or not SNOWFLAKE.fullmatch(sent["id"])):
                raise ControlError("discord_review_delivery_uncertain", "Discord did not confirm the voice review delivery")
            with db:
                db.execute("INSERT INTO voice_reviews (id, message_id, expires, proposed) VALUES (?, ?, ?, ?)",
                           (identifier, sent["id"], deadline, proposal))
            return "voice_discord_awaiting_reply"
        if review["reply"] is None:
            return "voice_discord_awaiting_reply"
        choice = review["proposed"] if review["action"] == "yes" else interpret_answer(question, review["reply"])
        if choice is None:
            post_once(discord, channel, "unclear:" + review["interaction_id"],
                      "I couldn’t identify one choice. Use Other again and name or number one listed option.")
            with db:
                db.execute("UPDATE voice_reviews SET action = NULL, reply = NULL WHERE id = ?", (identifier,))
            return "voice_discord_awaiting_reply"
        submit_discord_answer(db, discord, config, delivery, choice, notify=True)
        with db:
            db.execute("UPDATE voice_reviews SET action = 'closed', reply = NULL WHERE id = ?", (identifier,))
        return "voice_discord_confirmed"
