"""Deliver manager-assessed blockers under the saved delegation approval."""

import json
import sqlite3
import time
from contextlib import ExitStack, closing
from datetime import datetime, timedelta
from threading import Event, Thread

from .config import Config, ConfigError
from .contact_policy import Channel
from .db import Store
from .discord_clarification import Discord, discord_command
from .discord_interactions import review_voice
from .models import ControlError, ProviderRateLimit
from .voice_clarification import read_question


POLL_SECONDS = 15
MAX_QUESTION_AGE = 24 * 60 * 60


class Outreach:
    def __init__(self, config: Config, store: Store, activity, *, clock=time.time):
        assert config.contact is not None and config.settings_dir is not None
        self.config, self.store, self.activity, self.clock = config, store, activity, clock
        self.policy, self.settings = config.contact, config.settings_dir
        self.interactions_enabled = False
        self.stopping = Event()
        self.changed = Event()
        self.thread = Thread(target=self.run, name="nox-outreach", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        self.wake()
        self.thread.join(timeout=5)

    def wake(self) -> None:
        self.changed.set()

    def run(self) -> None:
        while not self.stopping.is_set():
            try:
                with ExitStack() as stack:
                    leased = False

                    def ensure_lease() -> None:
                        nonlocal leased
                        if not leased:
                            stack.enter_context(self.activity.hold())
                            leased = True

                    self.changed.clear()
                    while not self.stopping.is_set() and self.process(ensure_lease):
                        self.changed.wait(POLL_SECONDS)
                        self.changed.clear()
            except (sqlite3.Error, OSError, ControlError):
                print("nox: automatic contact temporarily unavailable", flush=True)
            if not self.stopping.is_set():
                self.changed.wait(POLL_SECONDS)

    def pending(self) -> list[sqlite3.Row]:
        with closing(self.store.connect()) as db:
            return db.execute(
                """SELECT c.id, c.job_id, c.reviewed_at, c.contact_status, d.contact_approval, d.repository,
                          dm.clarification_id AS dm_attempt, voice.clarification_id AS voice_attempt
                   FROM clarifications AS c JOIN jobs AS j ON j.id = c.job_id
                   JOIN delegations AS d ON d.id = j.delegation_id
                   LEFT JOIN contact_attempts AS dm ON dm.job_id = j.id AND dm.channel = 'discord'
                   LEFT JOIN contact_attempts AS voice ON voice.job_id = j.id AND voice.channel = 'voice'
                   WHERE c.status = 'awaiting_answer' AND j.status = 'awaiting_clarification'
                     AND c.session_id = j.session_id AND d.contact_approval IS NOT NULL AND c.contact_finished = 0
                   ORDER BY c.reviewed_at, c.rowid""",
            ).fetchall()

    def status(self, row, outcome: str, *, finished: bool = False) -> None:
        with closing(self.store.connect()) as db, db:
            db.execute("""UPDATE clarifications SET contact_status = ?, contact_finished = ? WHERE id = ?
                          AND (contact_status IS NOT ? OR contact_finished <> ?)""",
                       (outcome, finished, row["id"], outcome, finished))

    def reserve(self, row, channel: Channel) -> str | None:
        """Spend budget and record the attempt in the same transaction, before provider I/O."""
        now = self.clock()
        if not self.policy.permits_time(now):
            return "quiet_hours"
        local = datetime.fromtimestamp(now, self.policy.timezone)
        day_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        if self.policy.window_start > self.policy.window_end and local.time() < self.policy.window_end:
            day_start -= timedelta(days=1)
        limit = self.policy.messages_per_day if channel == "discord" else self.policy.calls_per_day
        with closing(self.store.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                """SELECT 1 FROM clarifications AS c JOIN jobs AS j ON j.id = c.job_id
                   WHERE c.id = ? AND c.status = 'awaiting_answer' AND j.status = 'awaiting_clarification'
                     AND c.session_id = j.session_id AND c.contact_finished = 0""", (row["id"],),
            ).fetchone():
                return "no_longer_pending"
            count, last = db.execute(
                """SELECT COUNT(CASE WHEN attempted_at >= ? THEN 1 END), MAX(attempted_at)
                   FROM contact_attempts WHERE channel = ?""", (day_start.timestamp(), channel),
            ).fetchone()
            if count >= limit:
                return "daily_limit"
            if last is not None and now - last < self.policy.cooldown_minutes * 60:
                return "cooldown"
            inserted = db.execute(
                "INSERT OR IGNORE INTO contact_attempts VALUES (?, ?, ?, ?)",
                (row["job_id"], row["id"], channel, now),
            ).rowcount
            return None if inserted else "already_attempted"

    def retry_at(self, channel: Channel) -> float:
        with closing(self.store.connect()) as db:
            row = db.execute("SELECT retry_at FROM contact_provider_limits WHERE channel = ?", (channel,)).fetchone()
            return row[0] if row else 0

    def record_rate_limit(self, channel: Channel, delay: float) -> None:
        with closing(self.store.connect()) as db, db:
            db.execute("""INSERT INTO contact_provider_limits VALUES (?, ?)
                          ON CONFLICT (channel) DO UPDATE SET retry_at = MAX(retry_at, excluded.retry_at)""",
                       (channel, self.clock() + delay))

    def guard_delivery(self, row, channel: Channel) -> None:
        now = self.clock()
        if (self.stopping.is_set() or self.activity.lost.is_set() or not self.policy.permits_time(now)
                or now - row["reviewed_at"] >= MAX_QUESTION_AGE or self.store.snoozed(channel, now)):
            raise ControlError("contact_window_closed", "Automatic contact is outside the active contact window")
        question = self.store.question(row["id"])
        job = self.store.job(row["job_id"])
        if (question["status"] != "awaiting_answer" or job["status"] != "awaiting_clarification"
                or question["session_id"] != job["session_id"]):
            raise ControlError("contact_no_longer_pending", "The clarification already has an answer")

    def voice_review(self, row, approval, state, ensure_lease) -> bool:
        proposed = (state / "answer.json").is_file()
        if not self.interactions_enabled or not (proposed or (state / "answered-and-hung-up").is_file()):
            self.status(row, "voice_confirmation_pending" if proposed else "voice_delivery_uncertain", finished=True)
            return False
        if self.clock() < self.retry_at("discord"):
            return False
        ensure_lease()
        try:
            discord = Discord.load(self.settings / "discord.toml", default_recipient=self.policy.discord_recipient)
            if discord.recipient != approval["discord"]:
                raise ControlError("discord_recipient_mismatch", "Discord recipient differs from the approved contact policy")
            outcome = review_voice(self.config, discord, row["id"], state,
                                   approved_channel=approval.get("discord_channel"),
                                   deadline=row["reviewed_at"] + MAX_QUESTION_AGE)
        except ProviderRateLimit as exc:
            self.record_rate_limit("discord", exc.retry_after)
            self.status(row, exc.code)
            return False
        except ConfigError:
            self.status(row, "discord_config_invalid", finished=True)
            return False
        except ControlError as exc:
            retryable = exc.code in {"discord_interpretation_unavailable", "discord_unavailable"}
            self.status(row, exc.code, finished=not retryable)
            return retryable
        self.status(row, outcome, finished=outcome == "voice_discord_confirmed")
        return outcome == "voice_discord_awaiting_reply"

    def voice(self, row, approval, ensure_lease) -> bool:
        state = self.config.state_dir / "contact-voice" / row["id"]
        if row["voice_attempt"] == row["id"]:
            return self.voice_review(row, approval, state, ensure_lease)
        if row["voice_attempt"]:
            self.status(row, "voice_job_limit", finished=True)
            return False
        if self.clock() < self.retry_at("voice"):
            self.status(row, "voice_provider_wait")
            return False
        if self.store.snoozed("voice", self.clock()):
            self.status(row, "voice_snoozed")
            return False
        try:
            from .voice_receiver import ClientError, Settings, run_receiver
        except ImportError:
            self.status(row, "voice_receiver_unavailable", finished=True)
            return False
        try:
            settings = Settings.load(self.settings / "voice.toml")
            if settings.destination != self.policy.sip_destination:
                raise ControlError("voice_recipient_mismatch", "Voice recipient differs from the approved contact policy")
            if not self.policy.permits_time(self.clock()):
                self.status(row, "voice_quiet_hours")
                return False
            question = read_question(self.config.socket_path, row["id"])
            if reason := self.reserve(row, "voice"):
                self.status(row, "voice_" + reason, finished=reason in {"no_longer_pending", "already_attempted"})
                return False
            ensure_lease()
            state.parent.mkdir(mode=0o700, exist_ok=True)
            report = run_receiver(settings, state, settings.receiver_port, True, False, question,
                                  before_dial=lambda: self.guard_delivery(row, "voice"), literal_only=not self.interactions_enabled)
            if self.interactions_enabled and (report.get("confirmation_pending") or report.get("answered_and_hung_up")):
                return self.voice_review(row, approval, state, ensure_lease)
            if report.get("confirmation_pending"):
                outcome = "voice_confirmation_pending"
            elif report.get("dial_error"):
                outcome = "voice_delivery_uncertain"
            else:
                outcome = "voice_unresolved"
        except ProviderRateLimit as exc:
            self.record_rate_limit("voice", exc.retry_after)
            outcome = exc.code
        except ControlError as exc:
            outcome = exc.code
        except (OSError, sqlite3.Error, ClientError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            outcome = "voice_failed"
        self.status(row, outcome, finished=True)
        return False

    def discord(self, row, approval: dict, ensure_lease) -> bool:
        sending = row["dm_attempt"] is None
        if row["dm_attempt"] not in (None, row["id"]):
            self.status(row, "discord_job_limit", finished=True)
            return False
        if self.clock() < self.retry_at("discord"):
            self.status(row, "discord_rate_limited")
            return False
        if sending and not self.policy.permits_time(self.clock()):
            self.status(row, "discord_quiet_hours")
            return False
        if sending and self.store.snoozed("discord", self.clock()):
            self.status(row, "discord_snoozed")
            return False
        if sending and (reason := self.reserve(row, "discord")):
            self.status(row, "discord_" + reason, finished=reason in {"no_longer_pending", "already_attempted"})
            return False
        ensure_lease()
        try:
            result = discord_command(self.config, self.settings / "discord.toml", row["id"], sending=sending,
                                     expected_recipient=self.policy.discord_recipient,
                                     expected_channel=approval.get("discord_channel"),
                                     reply_window=self.policy.reply_minutes * 60,
                                     before_send=lambda: self.guard_delivery(row, "discord"))
        except ProviderRateLimit as exc:
            self.record_rate_limit("discord", exc.retry_after)
            self.status(row, exc.code, finished=sending)
            return False
        except ConfigError:
            self.status(row, "discord_config_invalid", finished=True)
            return False
        except ControlError as exc:
            retryable = not sending and exc.code in {"discord_interpretation_unavailable", "discord_unavailable"}
            self.status(row, exc.code, finished=not retryable)
            return retryable
        outcome = result["status"]
        if outcome in {"sent", "already_sent", "awaiting_reply"}:
            self.status(row, "discord_awaiting_reply")
            return True
        if outcome == "expired" and "voice" in approval:
            self.status(row, "discord_expired")
            return self.voice(row, approval, ensure_lease)
        else:
            self.status(row, "discord_" + outcome, finished=True)
        return False

    def process(self, ensure_lease=lambda: None) -> bool:
        """Return true while actively waiting to collect a Discord reply."""
        awaiting_reply = False
        for row in self.pending():
            if self.stopping.is_set():
                break
            approval = json.loads(row["contact_approval"])
            if approval != self.policy.approval(approval["mode"]):
                self.status(row, "contact_scope_changed", finished=True)
            elif not row["reviewed_at"] or self.clock() - row["reviewed_at"] >= MAX_QUESTION_AGE:
                self.status(row, "contact_expired", finished=True)
            elif row["voice_attempt"] == row["id"] or row["contact_status"] in {"discord_expired", "voice_quiet_hours", "voice_daily_limit", "voice_cooldown",
                                           "voice_provider_wait", "voice_snoozed"}:
                awaiting_reply |= self.voice(row, approval, ensure_lease)
            else:
                awaiting_reply |= self.discord(row, approval, ensure_lease)
        return awaiting_reply
