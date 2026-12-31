"""Public issue requests and an optional loopback-only operator interface."""

import argparse
import hmac
import http.client
import json
import mimetypes
import os
import re
import secrets
import sqlite3
from collections import deque
from contextlib import closing
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from .api import request
from .backlog import parse_policy
from .config import Config, ConfigError, valid_repository
from .db import Store
from .github import GitHub, repo_route
from .models import ControlError, DelegationRequest, IDENTIFIER

WEB = Path(__file__).resolve().parents[2] / "web_final" / "server_templates"
EXAMPLE = "superfly/flyctl"
EXAMPLE_ISSUE = 6439
EXAMPLE_PROMPT = "Solve the selected issue. Keep the change focused, run the approved tests, and open a pull request for review."
MAX_ISSUES = 5
PAGES = {"/": ("Home", "home"), "/demo": ("Live demo", "demo"),
         "/runs": ("Execution", "runs"), "/setup": ("Setup", "setup")}
JOB_FIELDS = ("id", "issue_number", "status", "started_at", "finished_at", "last_error", "contact_status")
QUESTION_FIELDS = ("id", "status", "context", "options", "recommendation", "consequence",
                   "choice", "confirmed_at", "manager_confirmed", "reviewed_at", "contact_status")


class WebError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def repository_url(value: object) -> str:
    if not isinstance(value, str) or len(value) > 240:
        raise WebError(400, "Enter an HTTPS GitHub repository URL.")
    try:
        url = urlsplit(value.strip())
    except ValueError:
        raise WebError(400, "Enter an HTTPS GitHub repository URL.") from None
    slug = url.path.removeprefix("/").removesuffix("/").removesuffix(".git")
    if (url.scheme != "https" or url.netloc != "github.com" or url.query or url.fragment
            or not valid_repository(slug)):
        raise WebError(400, "Enter a repository URL such as https://github.com/superfly/flyctl.")
    return slug


def issues_view(payload: object, repo: str) -> list[dict]:
    if not isinstance(payload, list):
        raise WebError(502, "GitHub returned an invalid issue list.")
    result = []
    for item in payload:
        if (not isinstance(item, dict) or "pull_request" in item or item.get("state") != "open"
                or type(item.get("number")) is not int or not 0 < item["number"] < 2**53
                or not isinstance(item.get("title"), str)):
            continue
        number = item["number"]
        labels = item.get("labels") or []
        result.append({"number": number, "title": item["title"][:256],
                       "body": str(item.get("body") or "")[:16000],
                       "url": f"https://github.com/{repo}/issues/{number}",
                       "labels": [label["name"][:60] for label in labels[:10]
                                  if isinstance(label, dict) and isinstance(label.get("name"), str)],
                       "updated": item.get("updated_at"), "comments": item.get("comments", 0)})
    return result


class PublicGitHub:
    """Anonymous HTTPS with a fixed upstream, bounded cache and request budget."""

    def __init__(self):
        self.lock = Lock()
        self.cache = {}
        self.lookups = deque()

    def issues(self, repo: str, number: int | None = None) -> list[dict]:
        key = (repo.lower(), number)
        with self.lock:
            now = monotonic()
            if key in self.cache and now < self.cache[key][0]:
                return self.cache[key][1]
            while self.lookups and self.lookups[0] <= now - 3600:
                self.lookups.popleft()
            if len(self.lookups) >= 50:
                raise WebError(429, "The public GitHub lookup budget is exhausted. Try again later.")
            self.lookups.append(now)
            connection = http.client.HTTPSConnection("api.github.com", timeout=6)
            try:
                route = f"/issues/{number}" if number else "/issues?state=open&per_page=100"
                connection.request("GET", repo_route(repo) + route,
                                   headers={"User-Agent": "Personal-Engineering-Manager-Web",
                                            "Accept": "application/vnd.github+json"})
                response = connection.getresponse()
                if response.status == 404:
                    raise WebError(404, "GitHub could not find a public issue backlog for this URL.")
                if response.status in (403, 429):
                    raise WebError(429, "GitHub is limiting anonymous lookups. Try again later.")
                body = response.read(4 * 1024 * 1024 + 1)
                if response.status != 200 or len(body) > 4 * 1024 * 1024:
                    raise WebError(502, "GitHub could not return this backlog right now.")
                payload = json.loads(body)
                issues = issues_view([payload] if number else payload, repo)
                if number and not issues:
                    raise WebError(404, "GitHub did not return an open issue with that number.")
            except (OSError, http.client.HTTPException, ValueError, RecursionError):
                raise WebError(502, "Could not reach GitHub. Try loading the issues again.") from None
            finally:
                connection.close()
            if len(self.cache) >= 32:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = (now + 180, issues)
            return issues


class Inbox:
    """An unprivileged request queue. It never calls the agent."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY, repository TEXT NOT NULL, issues TEXT NOT NULL,
                prompt TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, delegation TEXT
            )""")

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def row(value) -> dict:
        return {**dict(value), "issues": json.loads(value["issues"])}

    def submit(self, repo: str, issues: list[int], prompt: str) -> dict:
        identifier = uuid4().hex
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM requests WHERE created < datetime('now','-7 days')")
            if db.execute("SELECT count(*) FROM requests").fetchone()[0] >= 100:
                raise WebError(429, "The demo request inbox is full. Try again later.")
            db.execute("INSERT INTO requests VALUES (?,?,?,?,?,datetime('now'),NULL)",
                       (identifier, repo, json.dumps(issues), prompt, "pending"))
            return self.row(db.execute("SELECT * FROM requests WHERE id=?", (identifier,)).fetchone())

    def get(self, identifier: str) -> dict:
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM requests WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise WebError(404, "This request was not found or has expired.")
        return self.row(row)

    def pending(self) -> list[dict]:
        with closing(self.connect()) as db:
            return [self.row(row) for row in db.execute(
                "SELECT * FROM requests WHERE status='pending' ORDER BY created DESC LIMIT 30")]

    def review(self, identifier: str, operation) -> dict:
        # Serialize decisions so a simultaneous decline cannot race a delegation.
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM requests WHERE id=?", (identifier,)).fetchone()
            if row is None:
                raise WebError(404, "This request was not found or has expired.")
            if row["status"] == "pending":
                delegation = operation(self.row(row)) if operation else None
                state = "started" if delegation else "declined"
                db.execute("UPDATE requests SET status=?, delegation=? WHERE id=?", (state, delegation, identifier))
                row = db.execute("SELECT * FROM requests WHERE id=?", (identifier,)).fetchone()
            return self.row(row)


def public_receipt(row: dict) -> dict:
    return {key: row[key] for key in ("id", "repository", "issues", "prompt", "created", "status")}


def submission(data: dict) -> tuple[str, list[int], str]:
    repo = repository_url(data.get("repository"))
    issues, prompt = data.get("issues"), data.get("prompt")
    if (not isinstance(issues, list) or not 1 <= len(issues) <= MAX_ISSUES
            or any(type(issue) is not int or not 0 < issue < 2**53 for issue in issues)
            or len(set(issues)) != len(issues)):
        raise WebError(400, f"Select between 1 and {MAX_ISSUES} distinct issues.")
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 2000 or "\x00" in prompt:
        raise WebError(400, "Write a delegation prompt of up to 2,000 characters.")
    try:
        prompt.encode("utf-8")
    except UnicodeError:
        raise WebError(400, "The prompt contains invalid text.") from None
    return repo, issues, prompt.strip()


def snapshot(store: Store, identifier: str) -> dict:
    """Project the durable run without returning paths, session IDs or test argv."""
    with closing(store.connect()) as db, db:
        db.execute("BEGIN")
        status = store.read(db, identifier)
        repo = status["repository"]
        plan = db.execute("SELECT schedule, manager_session FROM backlog_plans WHERE delegation_id=?",
                          (identifier,)).fetchone()
        schedule = json.loads(plan["schedule"]) if plan and plan["schedule"] else {}
        dependencies = {entry["issue"]: entry["depends_on"] for entry in schedule.get("jobs", [])}
        jobs, questions, events = [], [], []

        def event(at, actor, label, issue=None):
            if isinstance(at, (int, float)):
                at = datetime.fromtimestamp(at, UTC).isoformat()
            if at:
                events.append({"at": at.replace(" ", "T"), "actor": actor, "label": label, "issue": issue})

        event(status["created_at"], "Supervisor", "Delegation accepted")
        for job in status["jobs"]:
            number = job["issue_number"]
            result = {key: job[key] for key in JOB_FIELDS}
            result["depends_on"] = dependencies.get(number)
            url = job["pr_url"] or ""
            result["pr_url"] = url if re.fullmatch(
                rf"https://github\.com/{re.escape(repo)}/pull/[1-9][0-9]*", url, re.IGNORECASE) else None
            result["verification"] = ("passed" if job["tests"] else
                                      "failed" if job["last_error"] in {"verification_failed", "test_changed_worktree"}
                                      else "pending")
            result["resumed"] = bool(job["resume_run_id"])
            jobs.append(result)
            event(job["started_at"], "Worker", "Worker started", number)
            if result["pr_url"]:
                event(job["finished_at"], "Worker", "Verified change and opened a pull request", number)
            elif job["status"] in {"failed", "paused"}:
                event(job["finished_at"], "Worker", "Worker stopped", number)
        issue_by_job = {job["id"]: job for job in jobs}
        for row in db.execute("""SELECT c.* FROM clarifications c JOIN jobs j ON j.id=c.job_id
                                 WHERE j.delegation_id=? ORDER BY c.rowid""", (identifier,)):
            question = store.question_data(row)
            job = issue_by_job[question["job_id"]]
            if job["status"] == "canceled" or question["status"] == "pending_review":
                continue
            number = job["issue_number"]
            questions.append({**{key: question.get(key) for key in QUESTION_FIELDS},
                              "issue": number, "question": question["manager_question"] or question["question"]})
            event(question["reviewed_at"], "Manager", "Clarification reviewed", number)
            event(question["confirmed_at"], "Developer", "Decision confirmed", number)
        for attempt in db.execute("""SELECT a.channel,a.attempted_at,j.issue_number FROM contact_attempts a
                                     JOIN jobs j ON j.id=a.job_id WHERE j.delegation_id=?""", (identifier,)):
            channel = {"discord": "Discord", "voice": "SIP call"}.get(attempt["channel"], attempt["channel"])
            event(attempt["attempted_at"], "Outreach", f"{channel} attempt recorded",
                  attempt["issue_number"])
    return {"id": identifier, "repository": repo, "status": status["status"], "created_at": status["created_at"], "jobs": jobs,
            "questions": questions, "events": sorted(events, key=lambda item: item["at"], reverse=True),
            "manager": "planned" if dependencies else "planning" if plan and plan["manager_session"] else "waiting",
            "supervisor_error": status["supervisor_error"]}


class Workspace:
    def __init__(self, inbox: Inbox, config=None, policy_repo=None, policy=None):
        self.inbox, self.config = inbox, config
        self.policy_repo, self.policy = policy_repo, policy or {}
        self.github = PublicGitHub()
        self.token = secrets.token_urlsafe(32) if config else None
        self.store = Store(config.state_dir / "state.sqlite3") if config else None

    def socket(self, payload: dict) -> dict:
        return request(self.config.socket_path, payload, timeout=5)

    def owner_issues(self, repo: str, number: int | None = None) -> list[dict]:
        github = GitHub.discover()
        repository = github.repository(repo)
        if number:
            result = issues_view([github.object_request("GET", f"{repo_route(repo)}/issues/{number}")], repo)
            if not result:
                raise WebError(404, "GitHub did not return an open issue with that number.")
            return result
        return issues_view(github.request("GET", repo_route(repository.name) + "/issues?state=open&per_page=30"), repo)

    def start(self, repo: str, issues: list[int], prompt: str, key: str) -> str:
        if not self.config.automatic or self.policy_repo is None or repo.lower() != self.policy_repo.lower():
            raise WebError(403, "Start requires an automatic agent and an approved policy for this repository.")
        if any(str(issue) not in self.policy for issue in issues):
            raise WebError(403, "At least one issue is outside the owner-approved execution policy.")
        policy = {str(issue): self.policy[str(issue)] for issue in issues}
        parse_policy(policy, set(issues))
        payload = {"op": "delegate", "repository": self.policy_repo, "issues": issues, "constraints": prompt,
                   "policy": policy, "idempotency_key": key, "contact": "local"}
        DelegationRequest.parse(payload, self.config)
        return self.socket(payload)["delegation"]["id"]

    def answer(self, run_id: str, question_id: str, data: dict) -> dict:
        if set(data) != {"choice", "confirmed"} or data["confirmed"] is not True:
            raise WebError(400, "Explicitly confirm the selected option.")
        run = self.socket({"op": "status", "delegation_id": run_id})
        question = self.socket({"op": "clarification", "clarification_id": question_id})
        if not any(job["id"] == question["job_id"] for job in run["jobs"]):
            raise WebError(404, "This clarification does not belong to the run.")
        result = self.socket({"op": "answer", "clarification_id": question_id, "job_id": question["job_id"],
                              "session_id": question["session_id"], **data})
        return {"accepted": result["accepted"]}


class WebHandler(BaseHTTPRequestHandler):
    timeout = 12
    server_version = "PersonalAgentWeb"
    sys_version = ""

    def log_message(self, *_):
        # Request URLs can contain unlisted inbox IDs.
        pass

    def send(self, status: int, body: bytes, kind: str, cache="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "font-src 'self'; img-src 'self'; connect-src 'self'; form-action 'self'; "
                         "base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def json(self, body: dict, status=200):
        self.send(status, json.dumps(body, ensure_ascii=True).encode(), "application/json; charset=utf-8")

    @property
    def app(self) -> Workspace:
        return self.server.workspace

    def owner(self) -> bool:
        host = self.headers.get("Host")
        port = self.server.server_port
        auth = self.headers.get("Authorization", "").encode("latin-1")
        return bool(self.app.token and host in {f"127.0.0.1:{port}", f"localhost:{port}"}
                    and hmac.compare_digest(auth, f"Bearer {self.app.token}".encode()))

    def require_owner(self):
        if not self.owner():
            raise WebError(401, "Connect to the local owner workspace to use this action.")

    def body(self) -> dict:
        if self.headers.get_content_type() != "application/json":
            raise WebError(415, "Send JSON for this action.")
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
            raise WebError(400, "A single bounded request body is required.")
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 10000:
                raise WebError(413, "The request is too large.")
            result = json.loads(self.rfile.read(length))
            if not isinstance(result, dict):
                raise ValueError
            return result
        except (ValueError, RecursionError):
            raise WebError(400, "The request is not a valid JSON object.") from None

    def dispatch(self, method: str):
        try:
            url = urlsplit(self.path)
            if url.netloc or url.scheme or url.fragment:
                raise WebError(400, "Invalid request URL.")
            if method == "POST":
                origin, host = self.headers.get("Origin"), self.headers.get("Host")
                if not host or origin not in {f"http://{host}", f"https://{host}"}:
                    raise WebError(403, "Submit requests from this website.")
                self.post(url.path, self.body())
            else:
                self.get(url.path, parse_qs(url.query, max_num_fields=8))
        except WebError as exc:
            self.json({"error": str(exc)}, exc.status)
        except ControlError as exc:
            status = 503 if exc.code in {
                "service_unavailable", "github_gateway_error", "connector_unavailable", "command_unavailable",
                "github_transport_error", "github_connector_unavailable", "github_discovery_failed",
            } else 404 if exc.code == "not_found" else 409
            message = str(exc) if self.owner() else "This request could not be completed."
            self.json({"error": message, "code": exc.code}, status)
        except (OSError, sqlite3.Error):
            self.json({"error": "The workspace is unavailable. Check the local service and retry."}, 503)
        except (ValueError, RecursionError):
            self.json({"error": "The request or stored record could not be read."}, 400)

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def get(self, path: str, query: dict):
        if path == "/api/site":
            return self.json({"example": f"https://github.com/{EXAMPLE}", "example_issue": EXAMPLE_ISSUE, "prompt": EXAMPLE_PROMPT,
                              "owner_available": bool(self.app.config), "max_issues": MAX_ISSUES})
        if path == "/api/session":
            self.require_owner()
            status = self.app.socket({"op": "health"})
            return self.json({"ready": status["ready"], "policy_repo": self.app.policy_repo,
                              "approved_issues": [int(number) for number in self.app.policy]})
        if path == "/api/issues":
            repo = repository_url(query.get("repository", [None])[0])
            number = query.get("number", [""])[0]
            if number and (not re.fullmatch(r"[1-9][0-9]{0,15}", number) or int(number) >= 2**53):
                raise WebError(400, "Enter a valid positive GitHub issue number.")
            number = int(number) if number else None
            if query.get("scope") == ["owner"]:
                self.require_owner()
                return self.json({"repository": repo, "issues": self.app.owner_issues(repo, number), "source": "connector"})
            return self.json({"repository": repo, "issues": self.app.github.issues(repo, number), "source": "public"})
        match = re.fullmatch(r"/api/requests/([0-9a-f]{32})", path)
        if match:
            return self.json(public_receipt(self.app.inbox.get(match[1])))
        if path == "/api/owner/inbox":
            self.require_owner()
            return self.json({"requests": [public_receipt(row) for row in self.app.inbox.pending()]})
        if path == "/api/owner/runs":
            self.require_owner()
            runs = self.app.socket({"op": "list"})["delegations"]
            return self.json({"runs": [{key: row[key] for key in ("id", "repository", "status", "created_at")}
                                      for row in runs]})
        match = re.fullmatch(r"/api/owner/runs/([0-9a-f]{32})", path)
        if match:
            self.require_owner()
            return self.json(snapshot(self.app.store, match[1]))
        if path in PAGES or re.fullmatch(r"/runs/(?:request/)?[0-9a-f]{32}", path):
            name, page = PAGES.get(path, PAGES["/runs"])
            html = self.server.template.replace("{{TITLE}}", name).replace("{{VIEW}}", page)
            html = html.replace("{{CONTENT}}", self.server.pages[page])
            return self.send(200, html.encode(), "text/html; charset=utf-8")
        if path in self.server.assets:
            body, kind = self.server.assets[path]
            cache = "no-store" if path.endswith((".css", ".js")) else "public, max-age=1800"
            return self.send(200, body, kind, cache)
        raise WebError(404, "This page was not found.")

    def post(self, path: str, data: dict):
        if path == "/api/requests":
            if set(data) != {"repository", "issues", "prompt"}:
                raise WebError(400, "Provide a repository, issue selection and prompt.")
            repo, issues, prompt = submission(data)
            listed = {item["number"] for item in self.app.github.issues(repo)}
            for number in set(issues) - listed:
                if number not in {item["number"] for item in self.app.github.issues(repo, number)}:
                    raise WebError(400, "Select open issues from this public repository.")
            return self.json(public_receipt(self.app.inbox.submit(repo, issues, prompt)), 201)
        self.require_owner()
        if path == "/api/owner/runs":
            if (set(data) != {"repository", "issues", "prompt", "idempotency_key", "confirmed"}
                    or data["confirmed"] is not True or not isinstance(data["idempotency_key"], str)
                    or not IDENTIFIER.fullmatch(data["idempotency_key"])):
                raise WebError(400, "Confirm the exact repository, issues and prompt to start.")
            repo, issues, prompt = submission(data)
            return self.json({"id": self.app.start(repo, issues, prompt, "browser-" + data["idempotency_key"])}, 201)
        match = re.fullmatch(r"/api/owner/inbox/([0-9a-f]{32})/(approve|decline)", path)
        if match:
            if data != {"confirmed": True}:
                raise WebError(400, "Review the request and confirm this action.")
            def approve(row):
                return self.app.start(row["repository"], row["issues"], row["prompt"], "inbox-" + match[1])
            row = self.app.inbox.review(match[1], approve if match[2] == "approve" else None)
            return self.json({"status": row["status"], "id": row["delegation"]})
        match = re.fullmatch(r"/api/owner/runs/([0-9a-f]{32})/questions/([0-9a-f]{32})", path)
        if match:
            return self.json(self.app.answer(match[1], match[2], data))
        raise WebError(404, "This action was not found.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--inbox", default=Path("build/web-requests.sqlite3"), type=Path)
    parser.add_argument("--config", type=Path, help="Connect a local owner instance to the agent")
    parser.add_argument("--repo", help="Repository covered by --policy")
    parser.add_argument("--policy", type=Path, help="Owner-approved issue policy JSON")
    args = parser.parse_args(argv)
    if args.config and (args.host != "127.0.0.1" or not args.port):
        parser.error("Owner workspace must bind to 127.0.0.1 on an explicit port.")
    if bool(args.repo) != bool(args.policy) or (args.policy and not args.config):
        parser.error("--policy requires both --repo and --config.")
    os.umask(0o077)
    try:
        config = Config.load(args.config) if args.config else None
        if args.repo and not valid_repository(args.repo):
            parser.error("The policy repository must be a GitHub OWNER/REPO.")
        policy = json.loads(args.policy.read_text()) if args.policy else {}
        if not isinstance(policy, dict) or len(policy) > 100 or any(
            not re.fullmatch(r"[1-9][0-9]{0,15}", key) for key in policy
        ):
            parser.error("Expected an issue policy keyed by GitHub issue number.")
        parse_policy(policy, {int(key) for key in policy})
        workspace = Workspace(Inbox(args.inbox), config, args.repo, policy)
        with ThreadingHTTPServer((args.host, args.port), WebHandler) as server:
            server.workspace = workspace
            server.template = (WEB / "base.html").read_text()
            server.pages = {name: (WEB / f"{name}.html").read_text() for _, name in PAGES.values()}
            server.assets = {
                "/assets/" + asset.name: (asset.read_bytes(), mimetypes.guess_type(asset)[0] or "application/octet-stream")
                for asset in (WEB / "assets").iterdir() if asset.is_file() and not asset.is_symlink()
                and asset.suffix in {".css", ".js", ".webp", ".woff2", ".svg"}
            }
            print(f"NOX at http://{args.host}:{server.server_port}", flush=True)
            if workspace.token:
                print(f"Local owner access code: {workspace.token}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    except (ConfigError, ControlError, ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Web workspace: {exc}\n")


if __name__ == "__main__":
    main()
