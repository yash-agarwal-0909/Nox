"""Separate, proposal-only browser agent with a durable spoken clarification."""

import argparse
import fcntl
import hmac
import json
import logging
import os
import re
import sqlite3
import stat
from contextlib import closing
from dataclasses import asdict
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Event, Lock, Thread
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from .adapters.codex import RuntimeFailure
from .config import Config, valid_repository
from .demo_providers import AUDIO_LIMIT, AUDIO_TYPES, Deepgram, DemoCodex, LocalGitHub, publish_proposal
from .git import Git
from .github import GitHub, Issue, Repository, repo_route
from .models import ControlError, IDENTIFIER
from .web import WebError, WebHandler, issues_view


LOG = logging.getLogger(__name__)
RUN_ROUTE = re.compile(r"/api/demo/runs/([0-9a-f]{32})(?:/(audio|transcription|answer|retry))?")
PUBLIC_FIELDS = ("id", "repository", "issue", "status", "issue_title", "question",
                 "transcript", "transcript_id", "pr_url", "error")
FAILURES = {
    "questioning": "The agent couldn't prepare the clarification. Try this step again.",
    "voicing": "Deepgram couldn't prepare the question audio. Try this step again.",
    "planning": "The agent couldn't finish the proposal. Try this step again.",
    "publishing": "GitHub couldn't verify the proposal pull request. Try this step again.",
}


def text_field(value: object, label: str, limit: int) -> str:
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit or "\x00" in value:
        raise WebError(400, f"Provide {label} of up to {limit:,} characters.")
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise WebError(400, "The request contains invalid text.") from None
    return value.strip()


def receipt(row: sqlite3.Row) -> dict:
    return {field: row[field] for field in PUBLIC_FIELDS} | {
        "has_audio": row["has_audio"],
        "can_retry": bool(row["error"] and row["failures"] < 3),
        "proposal": row["proposal"],
    }


class DemoRuns:
    def __init__(self, path: Path, repository: str):
        self.path, self.repository = path, repository
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS demo_runs (
                id TEXT PRIMARY KEY, request_key TEXT NOT NULL, repository TEXT NOT NULL,
                issue INTEGER NOT NULL, brief TEXT NOT NULL, question_task TEXT NOT NULL, proposal_task TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'questioning', created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                issue_title TEXT, context TEXT, question TEXT, audio BLOB, transcript TEXT, transcript_id TEXT,
                recordings INTEGER NOT NULL DEFAULT 0, proposal TEXT, pr_url TEXT, error TEXT,
                failures INTEGER NOT NULL DEFAULT 0, UNIQUE(repository, request_key)
            )""")

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def remove_expired(self) -> None:
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM demo_runs WHERE created < datetime('now', '-24 hours')")

    def get(self, db: sqlite3.Connection, identifier: str) -> sqlite3.Row:
        columns = ", ".join(PUBLIC_FIELDS)
        row = db.execute(f"""SELECT {columns}, failures, recordings, audio IS NOT NULL AS has_audio,
                           CASE WHEN status='completed' THEN proposal END AS proposal
                           FROM demo_runs WHERE id=? AND repository=?""", (identifier, self.repository)).fetchone()
        if row is None:
            raise WebError(404, "This demo run was not found or has expired.")
        return row

    def read(self, identifier: str) -> sqlite3.Row:
        with closing(self.connect()) as db:
            return self.get(db, identifier)

    def audio(self, identifier: str) -> bytes:
        with closing(self.connect()) as db:
            row = db.execute("SELECT audio FROM demo_runs WHERE id=? AND repository=?",
                             (identifier, self.repository)).fetchone()
        if row is None or row["audio"] is None:
            raise WebError(404, "The clarification audio is not ready yet.")
        return row["audio"]

    def submit(self, data: dict) -> sqlite3.Row:
        fields = {"request_key", "issue", "brief", "question_task", "proposal_task"}
        if set(data) != fields or not isinstance(data["request_key"], str) or not IDENTIFIER.fullmatch(data["request_key"]):
            raise WebError(400, "Send a complete demo request.")
        issue = data["issue"]
        if type(issue) is not int or not 0 < issue < 2**53:
            raise WebError(400, "Choose one open issue.")
        key = data["request_key"]
        brief = text_field(data["brief"], "a brief", 2000)
        question_task = text_field(data["question_task"], "a clarification task", 1800)
        proposal_task = text_field(data["proposal_task"], "a proposal task", 1800)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM demo_runs WHERE created < datetime('now', '-24 hours')")
            prior = db.execute(
                "SELECT id, issue, brief, question_task, proposal_task FROM demo_runs WHERE repository=? AND request_key=?",
                (self.repository, key),
            ).fetchone()
            if prior:
                if tuple(prior)[1:] != (issue, brief, question_task, proposal_task):
                    raise WebError(409, "Start a new demo when the brief or selected issue changes.")
                return self.get(db, prior["id"])
            recent = db.execute("SELECT count(*) FROM demo_runs WHERE created >= datetime('now', '-1 hour')").fetchone()[0]
            if recent >= 24:
                raise WebError(429, "The demo has reached its hourly limit. Try again later.")
            identifier = uuid4().hex
            db.execute("""INSERT INTO demo_runs (id, request_key, repository, issue, brief, question_task, proposal_task)
                          VALUES (?, ?, ?, ?, ?, ?, ?)""",
                       (identifier, key, self.repository, issue, brief, question_task, proposal_task))
            return self.get(db, identifier)

    def next(self) -> sqlite3.Row | None:
        with closing(self.connect()) as db:
            return db.execute("""SELECT id, issue, status, brief, question_task, proposal_task,
                                context, question, transcript, proposal
                                FROM demo_runs WHERE repository=? AND error IS NULL
                                AND status IN ('questioning','voicing','planning','publishing')
                                ORDER BY status IN ('planning','publishing') DESC, created, rowid LIMIT 1""",
                              (self.repository,)).fetchone()

    def advance(self, identifier: str, sql: str, parameters: tuple) -> None:
        with closing(self.connect()) as db, db:
            db.execute(f"UPDATE demo_runs SET {sql} WHERE id=?", (*parameters, identifier))

    def begin_recording(self, identifier: str) -> None:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = self.get(db, identifier)
            if row["status"] != "awaiting_reply":
                raise WebError(409, "This demo is not waiting for a recording.")
            if row["recordings"] >= 8:
                raise WebError(429, "This run has reached its recording limit. Start a new demo to try again.")
            db.execute("UPDATE demo_runs SET recordings=recordings+1 WHERE id=?", (identifier,))

    def save_transcript(self, identifier: str, transcript: str) -> sqlite3.Row:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            updated = db.execute("""UPDATE demo_runs SET transcript=?, transcript_id=? WHERE id=?
                                    AND status='awaiting_reply'""", (transcript, uuid4().hex, identifier))
            if updated.rowcount != 1:
                raise WebError(409, "This demo already has an answer.")
            return self.get(db, identifier)

    def answer(self, identifier: str, data: dict) -> sqlite3.Row:
        if set(data) != {"transcript_id"} or not isinstance(data["transcript_id"], str):
            raise WebError(400, "Confirm a recorded reply.")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = self.get(db, identifier)
            if not row["transcript_id"] or data["transcript_id"] != row["transcript_id"]:
                raise WebError(409, "Record your reply and review its current transcript.")
            if row["status"] == "awaiting_reply":
                db.execute("UPDATE demo_runs SET status='planning' WHERE id=?", (identifier,))
            return self.get(db, identifier)

    def retry(self, identifier: str) -> sqlite3.Row:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = self.get(db, identifier)
            if row["failures"] >= 3:
                raise WebError(409, "This run has reached its retry limit. Start a new demo to try again.")
            db.execute("UPDATE demo_runs SET error=NULL WHERE id=?", (identifier,))
            return self.get(db, identifier)


class DemoAgent:
    def __init__(self, runs: DemoRuns, github, git: Git, voice: Deepgram, runtime: DemoCodex, issue: int | None):
        self.runs, self.github, self.git, self.voice, self.runtime = runs, github, git, voice, runtime
        self.example_issue = issue
        self.work = Event()
        self.stop = Event()
        self.transcriptions = BoundedSemaphore(2)
        self.catalog_lock = Lock()
        self.catalog: tuple[float, list[dict]] = (0, [])

    def site(self) -> dict:
        with self.catalog_lock:
            if self.catalog[0] <= monotonic():
                github = self.github()
                route = repo_route(self.runs.repository)
                found = issues_view(github.request("GET", route + "/issues?state=open&per_page=30"),
                                    self.runs.repository)
                if self.example_issue and all(item["number"] != self.example_issue for item in found):
                    try:
                        selected = github.object_request("GET", f"{route}/issues/{self.example_issue}")
                        found = issues_view([selected], self.runs.repository) + found
                    except ControlError:
                        pass
                self.catalog = (monotonic() + 60, found)
            return {"repository": self.runs.repository, "example_issue": self.example_issue,
                    "issues": self.catalog[1]}

    def run(self) -> None:
        clean_at = 0.0
        while not self.stop.is_set():
            try:
                self.work.clear()
                if monotonic() >= clean_at:
                    self.runs.remove_expired()
                    clean_at = monotonic() + 60
                if row := self.runs.next():
                    self.step(row)
                else:
                    self.work.wait(2)
            except sqlite3.Error:
                LOG.exception("The demo queue could not be read or updated")
                self.stop.wait(2)

    def step(self, row: sqlite3.Row) -> None:
        identifier, state = row["id"], row["status"]
        try:
            if state == "questioning":
                github = self.github()
                repository = github.repository(self.runs.repository)
                issue = github.issue(repository, row["issue"])
                context = {"repository": asdict(repository), "issue": asdict(issue) | {"body": issue.body[:6500]}}
                question = self.runtime.generate(
                    row["question_task"], {**context, "brief": row["brief"]}, "question", 500,
                )
                self.runs.advance(identifier, """context=?, issue_title=?, question=?,
                                  status='voicing', failures=0""",
                                  (json.dumps(context), issue.title, question))
            elif state == "voicing":
                audio = self.voice.speak(row["question"])
                self.runs.advance(identifier, "audio=?, status='awaiting_reply', failures=0", (audio,))
            elif state == "planning":
                context = json.loads(row["context"]) | {
                    "brief": row["brief"], "question": row["question"], "spoken_reply": row["transcript"],
                }
                proposal = self.runtime.generate(row["proposal_task"], context, "proposal", 3200)
                self.runs.advance(identifier, "proposal=?, status='publishing', failures=0", (proposal,))
            elif state == "publishing":
                context = json.loads(row["context"])
                github = self.github()
                repository = github.repository(self.runs.repository)
                url = publish_proposal(github, self.git, repository, Issue(**context["issue"]), identifier, row["proposal"])
                self.runs.advance(identifier, "pr_url=?, status='completed', failures=0", (url,))
        except (ControlError, RuntimeFailure) as exc:
            detail = str(exc) if isinstance(exc, ControlError) else exc.kind
            LOG.warning("Demo run %s failed during %s: %s", identifier, state, detail)
            self.runs.advance(identifier, "error=?, failures=failures+1", (FAILURES[state],))

    def transcribe(self, identifier: str, data: bytes, content_type: str) -> sqlite3.Row:
        if not self.transcriptions.acquire(blocking=False):
            raise WebError(429, "Transcription is busy. Send the recording again in a moment.")
        try:
            self.runs.begin_recording(identifier)
            try:
                transcript = self.voice.transcribe(data, content_type)
            except ControlError as exc:
                LOG.warning("Demo transcription failed: %s", exc)
                raise WebError(502, "Deepgram couldn't transcribe the recording. Try sending it again.") from exc
            if not transcript:
                raise WebError(422, "No speech was detected. Record your reply again.")
            return self.runs.save_transcript(identifier, transcript)
        finally:
            self.transcriptions.release()


class DemoHandler(WebHandler):
    def dispatch(self, method: str):
        try:
            token = self.server.demo_token.encode("ascii")
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode("latin-1"), b"Bearer " + token):
                raise WebError(401, "The live demo connection is not configured.")
            url = urlsplit(self.path)
            if url.scheme or url.netloc or url.query or url.fragment:
                raise WebError(404, "The demo endpoint was not found.")
            if method == "POST":
                host = self.headers.get("Host")
                if not host or self.headers.get("Origin") not in {f"http://{host}", f"https://{host}"}:
                    raise WebError(403, "Submit from the demo website.")
            self.handle_demo(method, url.path)
        except WebError as exc:
            self.json({"error": str(exc)}, exc.status)
        except (OSError, sqlite3.Error, ControlError) as exc:
            LOG.warning("Demo endpoint unavailable: %s", type(exc).__name__)
            self.json({"error": "The live demo service could not complete the request. Try again."}, 503)
        except (ValueError, RecursionError):
            self.json({"error": "The demo request could not be read."}, 400)

    def handle_demo(self, method: str, path: str):
        agent = self.server.demo_agent
        if method == "GET" and path == "/api/demo/site":
            return self.json(agent.site())
        if method == "POST" and path == "/api/demo/runs":
            row = agent.runs.submit(self.body())
            agent.work.set()
            return self.json(receipt(row), 202)
        match = RUN_ROUTE.fullmatch(path)
        if not match:
            raise WebError(404, "The demo endpoint was not found.")
        identifier, action = match.groups()
        if method == "GET" and action is None:
            return self.json(receipt(agent.runs.read(identifier)))
        if method == "GET" and action == "audio":
            return self.send(200, agent.runs.audio(identifier), "audio/mpeg")
        if method == "POST" and action == "transcription":
            data, content_type = self.audio_body()
            return self.json(receipt(agent.transcribe(identifier, data, content_type)))
        if method == "POST" and action == "answer":
            row = agent.runs.answer(identifier, self.body())
        elif method == "POST" and action == "retry" and self.body() == {}:
            row = agent.runs.retry(identifier)
        else:
            raise WebError(404, "The demo endpoint was not found.")
        agent.work.set()
        return self.json(receipt(row), 202)

    def audio_body(self) -> tuple[bytes, str]:
        content_type = self.headers.get_content_type()
        if content_type not in AUDIO_TYPES:
            raise WebError(415, "Record an audio reply in the browser.")
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0]):
            raise WebError(400, "Send one bounded audio recording.")
        length = int(lengths[0])
        if not 0 < length <= AUDIO_LIMIT:
            raise WebError(413, "Record a reply of up to 30 seconds.")
        data = self.rfile.read(length)
        if len(data) != length:
            raise WebError(400, "The recording was incomplete.")
        return data, content_type


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="Agent profile for the demo")
    parser.add_argument("--repo", required=True, help="Repository where the demo may open proposal pull requests")
    parser.add_argument("--state", type=Path, required=True, help="Private directory for browser demo runs")
    parser.add_argument("--issue", type=int, help="Preselect this issue when it is open")
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--github", choices=("sprite", "gh"), default="sprite")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    os.umask(0o077)
    token = os.environ.get("PERSONAL_AGENT_DEMO_TOKEN", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", token):
        parser.error("Set PERSONAL_AGENT_DEMO_TOKEN to a random server token of at least 32 characters.")
    try:
        config = Config.load(args.config)
        repository = args.repo
        if not valid_repository(repository):
            parser.error("The demo repository must be a GitHub OWNER/REPO.")
        if args.issue is not None and not 0 < args.issue < 2**53:
            parser.error("The preselected issue must be a positive GitHub issue number.")
        args.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = args.state.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            parser.error("The demo state directory must be private and owned by the service user.")
        descriptor = os.open(args.state / "demo.lock", os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
        with os.fdopen(descriptor, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            agent = DemoAgent(
                DemoRuns(args.state / "demo.sqlite3", repository),
                GitHub.discover if args.github == "sprite" else LocalGitHub,
                Git.github(repository, config.git_transport),
                Deepgram(os.environ.get("DEEPGRAM_API_KEY")), DemoCodex(timeout=90), args.issue,
            )
            with ThreadingHTTPServer(("127.0.0.1", args.port), DemoHandler) as server:
                server.demo_agent, server.demo_token = agent, token
                thread = Thread(target=agent.run, name="browser-demo-agent", daemon=True)
                thread.start()
                LOG.info("Browser demo listening on 127.0.0.1:%s for %s", server.server_port, repository)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
                finally:
                    agent.stop.set()
                    agent.work.set()
                    agent.runtime.cancel_active()
                    thread.join()
    except (OSError, ValueError, ControlError, sqlite3.Error) as exc:
        parser.exit(1, f"Browser demo: {exc}\n")


if __name__ == "__main__":
    main()
