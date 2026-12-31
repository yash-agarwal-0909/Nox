import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from time import time
from uuid import uuid4

from .clarification import matching_choice, validate_question
from .models import ControlError, DelegationRequest


MIGRATIONS = (
    (
        """CREATE TABLE delegations (
            id TEXT PRIMARY KEY,
            idempotency_key TEXT NOT NULL UNIQUE,
            repository TEXT NOT NULL,
            constraints_text TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE jobs (
            id TEXT PRIMARY KEY,
            delegation_id TEXT NOT NULL REFERENCES delegations (id),
            issue_number INTEGER NOT NULL CHECK (issue_number > 0),
            position INTEGER NOT NULL,
            status TEXT NOT NULL,
            UNIQUE (delegation_id, issue_number),
            UNIQUE (delegation_id, position)
        )""",
    ),
    (
        "ALTER TABLE jobs ADD COLUMN session_id TEXT",
        "ALTER TABLE jobs ADD COLUMN worktree TEXT",
        "ALTER TABLE jobs ADD COLUMN branch TEXT",
        "ALTER TABLE jobs ADD COLUMN base_branch TEXT",
        "ALTER TABLE jobs ADD COLUMN head_sha TEXT",
        "ALTER TABLE jobs ADD COLUMN tests TEXT",
        "ALTER TABLE jobs ADD COLUMN pr_url TEXT",
        "ALTER TABLE jobs ADD COLUMN last_error TEXT",
    ),
    (
        """CREATE TABLE backlog_plans (
            delegation_id TEXT PRIMARY KEY REFERENCES delegations (id),
            policy TEXT NOT NULL,
            manager_session TEXT,
            schedule TEXT
        )""",
        "ALTER TABLE jobs ADD COLUMN started_at TEXT",
        "ALTER TABLE jobs ADD COLUMN finished_at TEXT",
    ),
    (
        "ALTER TABLE jobs ADD COLUMN base_sha TEXT",
        "ALTER TABLE jobs ADD COLUMN resume_run_id TEXT",
        """CREATE TABLE clarifications (
            id TEXT PRIMARY KEY,
            job_id TEXT NOT NULL REFERENCES jobs (id),
            session_id TEXT NOT NULL,
            payload TEXT NOT NULL,
            status TEXT NOT NULL,
            manager_question TEXT,
            choice TEXT,
            confirmed_at TEXT,
            manager_confirmed INTEGER NOT NULL DEFAULT 0
        )""",
        "CREATE UNIQUE INDEX one_active_clarification ON clarifications(job_id) WHERE status <> 'applied'",
    ),
    (
        "ALTER TABLE delegations ADD COLUMN submission_policy TEXT",
        "ALTER TABLE backlog_plans ADD COLUMN supervisor_error TEXT",
        "ALTER TABLE backlog_plans ADD COLUMN lease_acquired_at TEXT",
        "ALTER TABLE backlog_plans ADD COLUMN lease_released_at TEXT",
    ),
    (
        """CREATE TABLE runtime_hold (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            reason TEXT NOT NULL CHECK (reason IN ('auth_required', 'limit_reached'))
        )""",
        """INSERT INTO runtime_hold
           SELECT 1, supervisor_error FROM backlog_plans
           WHERE supervisor_error IN ('auth_required', 'limit_reached') LIMIT 1""",
    ),
    (
        """CREATE TABLE coding_runtime (
            id INTEGER PRIMARY KEY CHECK (id = 1), runtime TEXT NOT NULL CHECK (runtime IN ('codex', 'claude'))
        )""",
        """INSERT INTO coding_runtime SELECT 1, 'codex'
           WHERE EXISTS (SELECT 1 FROM jobs WHERE session_id IS NOT NULL)
              OR EXISTS (SELECT 1 FROM backlog_plans WHERE manager_session IS NOT NULL)""",
    ),
    (
        "ALTER TABLE delegations ADD COLUMN contact_approval TEXT",
        "ALTER TABLE clarifications ADD COLUMN reviewed_at REAL",
        "ALTER TABLE clarifications ADD COLUMN contact_status TEXT",
        "ALTER TABLE clarifications ADD COLUMN contact_finished INTEGER NOT NULL DEFAULT 0",
        """CREATE TABLE contact_attempts (
            job_id TEXT NOT NULL REFERENCES jobs (id),
            clarification_id TEXT NOT NULL REFERENCES clarifications (id),
            channel TEXT NOT NULL CHECK (channel IN ('discord', 'voice')),
            attempted_at REAL NOT NULL,
            PRIMARY KEY (job_id, channel)
        )""",
        "CREATE INDEX contact_attempts_by_channel ON contact_attempts (channel, attempted_at)",
        "CREATE TABLE contact_provider_limits (channel TEXT PRIMARY KEY, retry_at REAL NOT NULL)",
    ),
    (
        "ALTER TABLE jobs ADD COLUMN requested_action TEXT",
        "ALTER TABLE jobs ADD COLUMN publication_active INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE jobs ADD COLUMN control_reason TEXT",
        "ALTER TABLE jobs ADD COLUMN paused_from TEXT",
        "ALTER TABLE jobs ADD COLUMN priority_override INTEGER",
        "ALTER TABLE jobs ADD COLUMN recovery_approved INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE jobs ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE jobs ADD COLUMN retry_at REAL",
        "ALTER TABLE backlog_plans ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE backlog_plans ADD COLUMN retry_at REAL",
        """CREATE TABLE project_decisions (repository TEXT COLLATE NOCASE, name TEXT, decision TEXT NOT NULL,
                   PRIMARY KEY (repository, name))""",
        "CREATE TABLE contact_snooze (channel TEXT PRIMARY KEY, until REAL NOT NULL)",
    ),
)

JOB_FIELDS = {"session_id", "worktree", "branch", "base_branch", "base_sha", "head_sha", "tests", "pr_url",
              "last_error", "resume_run_id", "retry_at"}
JOB_TRANSITIONS = {
    "queued": {"running", "waiting_dependency"},
    "waiting_dependency": {"queued"},
    "running": {"running", "ready_for_pr", "paused", "failed"},
    "ready_for_pr": {"ready_for_pr", "pr_created"},
}


class Store:
    def __init__(self, path: Path):
        self.path = path

    def bind_runtime(self, runtime: str) -> None:
        if runtime == "fake":
            return
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO coding_runtime VALUES (1, ?)", (runtime,))
            if db.execute("SELECT runtime FROM coding_runtime WHERE id = 1").fetchone()[0] != runtime:
                raise ControlError("runtime_mismatch", "This state belongs to a different coding CLI. Use a separate profile.")

    def connect(self, *, create: bool = False) -> sqlite3.Connection:
        mode = "rwc" if create else "rw"
        db = sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def migrate(self) -> None:
        with closing(self.connect(create=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > len(MIGRATIONS):
                raise ControlError("schema_too_new", "State was created by a newer NOX release")
            for number, statements in enumerate(MIGRATIONS[version:], start=version + 1):
                for statement in statements:
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {number}")

    def ready(self) -> bool:
        try:
            with closing(self.connect()) as db:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                db.execute("SELECT id FROM delegations LIMIT 1")
                db.execute("SELECT id FROM jobs LIMIT 1")
                return version == len(MIGRATIONS)
        except sqlite3.Error:
            return False

    def submit(self, request: DelegationRequest, policy: str | None = None,
               contact: dict[str, str] | None = None, *, use_default_contact: bool = False) -> dict:
        approval = json.dumps(contact, sort_keys=True) if contact else None
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                "SELECT id, submission_policy, contact_approval FROM delegations WHERE idempotency_key = ?",
                (request.idempotency_key,),
            ).fetchone()
            if previous:
                existing = self.read(db, previous["id"])
                if (
                    existing["repository"].lower() != request.repository.lower()
                    or existing["constraints"] != request.constraints
                    or tuple(job["issue_number"] for job in existing["jobs"]) != request.issues
                    or previous["submission_policy"] != policy
                    or (not use_default_contact and previous["contact_approval"] != approval)
                ):
                    raise ControlError("idempotency_conflict", "This idempotency key already has a different request")
                return {"created": False, "delegation": existing}

            delegation_id = uuid4().hex
            created_at = datetime.now(UTC).isoformat(timespec="seconds")
            db.execute(
                """INSERT INTO delegations (id, idempotency_key, repository, constraints_text, status, created_at, contact_approval)
                   VALUES (?, ?, ?, ?, 'queued', ?, ?)""",
                (delegation_id, request.idempotency_key, request.repository, request.constraints, created_at, approval),
            )
            db.executemany(
                """INSERT INTO jobs (id, delegation_id, issue_number, position, status)
                   VALUES (?, ?, ?, ?, 'queued')""",
                ((uuid4().hex, delegation_id, issue, position) for position, issue in enumerate(request.issues)),
            )
            if policy is not None:
                db.execute("UPDATE delegations SET submission_policy = ? WHERE id = ?", (policy, delegation_id))
                db.execute("INSERT INTO backlog_plans (delegation_id, policy) VALUES (?, ?)", (delegation_id, policy))
            return {"created": True, "delegation": self.read(db, delegation_id)}

    def pending_automatic(self) -> list[tuple[str, str]]:
        with closing(self.connect()) as db:
            if db.execute("SELECT 1 FROM jobs WHERE status = 'running' LIMIT 1").fetchone():
                return []
            return [tuple(row) for row in db.execute(
                """SELECT plans.delegation_id, plans.policy FROM backlog_plans AS plans
                   JOIN delegations ON delegations.id = plans.delegation_id
                   WHERE delegations.submission_policy IS NOT NULL AND plans.supervisor_error IS NULL
                   AND (plans.retry_at IS NULL OR plans.retry_at <= ?)
                   AND EXISTS (
                       SELECT 1 FROM jobs WHERE jobs.delegation_id = plans.delegation_id AND (
                           (jobs.status IN ('queued', 'ready_for_pr', 'waiting_dependency')
                              AND (jobs.retry_at IS NULL OR jobs.retry_at <= ?))
                           OR (jobs.status = 'awaiting_clarification' AND EXISTS (SELECT 1 FROM clarifications
                                      WHERE clarifications.job_id = jobs.id AND clarifications.status = 'pending_review')
                           )
                       )
                   ) ORDER BY delegations.rowid""",
                (time(), time()),
            )]

    def report(self, delegation_id: str) -> dict:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            report = self.read(db, delegation_id)
            jobs = {job["id"]: job for job in report["jobs"]}
            report["decisions"], report["blockers"] = [], []
            for row in db.execute("""SELECT c.* FROM clarifications c JOIN jobs j ON j.id = c.job_id
                                      WHERE j.delegation_id = ? ORDER BY c.rowid""", (delegation_id,)):
                question = self.question_data(row)
                job = jobs[question["job_id"]]
                entry = {"issue": job["issue_number"], "clarification_id": question["id"],
                         "question": question["manager_question"] or question["question"]}
                if question["choice"] is not None:
                    report["decisions"].append({**entry, "choice": question["choice"], "status": question["status"]})
                elif job["status"] != "canceled":
                    report["blockers"].append({**entry, "options": question["options"], "status": question["status"]})
            for job in jobs.values():
                job["test_argv"] = json.loads(job["tests"]) if job["tests"] else None
                job["verification"] = ("passed" if job["tests"] else
                                       "failed" if job["last_error"] in {"verification_failed", "test_changed_worktree"}
                                       else "pending")
            return report

    def control_job(self, job_id: str, action: str, reason: str = "", priority: int | None = None) -> dict:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            job = self.read_job(db, job_id)
            status = job["status"]
            if status in {"pr_created", "canceled"}:
                raise ControlError("job_state_conflict", "The job is already terminal")
            if action == "prioritize":
                db.execute("UPDATE jobs SET priority_override = ? WHERE id = ?", (priority, job_id))
            elif action == "pause" and status == "paused":
                return job
            elif action == "resume":
                if status != "paused":
                    raise ControlError("job_state_conflict", "Only a paused job can be resumed")
                restored = job["paused_from"] or "queued"
                db.execute("""UPDATE jobs SET status = ?, paused_from = NULL, control_reason = ?,
                              recovery_approved = ?, finished_at = NULL, retry_at = NULL, retry_count = 0 WHERE id = ?""",
                           (restored, reason, restored == "queued", job_id))
                db.execute("""UPDATE backlog_plans SET supervisor_error = NULL, retry_at = NULL, retry_count = 0
                              WHERE delegation_id = ? AND COALESCE(supervisor_error, '')
                              NOT IN ('auth_required', 'limit_reached')""", (job["delegation_id"],))
            elif status == "running" or job["publication_active"]:
                requested = "cancel" if job["requested_action"] == "cancel" else action
                db.execute("UPDATE jobs SET requested_action = ?, control_reason = ? WHERE id = ?",
                           (requested, reason, job_id))
            else:
                self.apply_control(db, job, action, reason)
            self.refresh_delegation(db, job["delegation_id"])
            return self.read_job(db, job_id)

    @staticmethod
    def apply_control(db: sqlite3.Connection, job: dict, action: str, reason: str) -> None:
        original = job["paused_from"] or job["status"]
        if original == "running":
            original = "queued"
        db.execute("""UPDATE jobs SET status = ?, paused_from = ?, requested_action = NULL, control_reason = ?
                      WHERE id = ?""", ("paused" if action == "pause" else "canceled",
                                         original if action == "pause" else None, reason, job["id"]))

    def settle_control(self, job_id: str) -> dict:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            job = self.read_job(db, job_id)
            if job["requested_action"] and not job["publication_active"]:
                self.apply_control(db, job, job["requested_action"], job["control_reason"])
                self.refresh_delegation(db, job["delegation_id"])
                job = self.read_job(db, job_id)
            return job

    def claim_publication(self, job_id: str) -> bool:
        with closing(self.connect()) as db, db:
            return db.execute("""UPDATE jobs SET publication_active = 1 WHERE id = ? AND status = 'ready_for_pr'
                                 AND publication_active = 0 AND requested_action IS NULL""", (job_id,)).rowcount == 1

    def end_publication(self, job_id: str) -> None:
        with closing(self.connect()) as db, db:
            db.execute("""UPDATE jobs SET publication_active = 0,
                          requested_action = CASE WHEN status = 'pr_created' THEN NULL ELSE requested_action END
                          WHERE id = ?""", (job_id,))

    def schedule_retry(self, job_id: str, phase: str, code: str) -> bool:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            job = self.read_job(db, job_id)
            if job["status"] != phase or job["requested_action"] or job["retry_count"] >= 3:
                return False
            db.execute("""UPDATE jobs SET status = ?, retry_count = retry_count + 1, retry_at = ?, last_error = ?,
                          recovery_approved = CASE WHEN ? THEN 1 ELSE recovery_approved END
                          WHERE id = ?""", ("queued" if phase == "running" else phase,
                                             time() + 30 * 2 ** job["retry_count"], code, code == "timeout", job_id))
            self.refresh_delegation(db, job["delegation_id"])
            return True

    def schedule_backlog_retry(self, identifier: str) -> bool:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT retry_count FROM backlog_plans WHERE delegation_id = ?", (identifier,)).fetchone()
            if row is None or row["retry_count"] >= 3:
                return False
            db.execute("""UPDATE backlog_plans SET retry_count = retry_count + 1, retry_at = ?
                          WHERE delegation_id = ?""", (time() + 30 * 2 ** row["retry_count"], identifier))
            return True

    def clear_backlog_retry(self, identifier: str) -> None:
        with closing(self.connect()) as db, db:
            db.execute("UPDATE backlog_plans SET retry_count = 0, retry_at = NULL WHERE delegation_id = ?", (identifier,))

    def project_decisions(self, repository: str) -> dict[str, str]:
        with closing(self.connect()) as db:
            return dict(db.execute("SELECT name, decision FROM project_decisions WHERE repository = ? ORDER BY name",
                                   (repository,)))

    def set_decision(self, repository: str, name: str, decision: str | None) -> dict:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if decision is None:
                db.execute("DELETE FROM project_decisions WHERE repository = ? AND name = ?", (repository, name))
            else:
                count = db.execute("SELECT COUNT(*) FROM project_decisions WHERE repository = ? AND name <> ?",
                                   (repository, name)).fetchone()[0]
                if count >= 20:
                    raise ControlError("decision_limit", "This repository already has 20 saved decisions")
                db.execute("""INSERT INTO project_decisions VALUES (?, ?, ?) ON CONFLICT (repository, name)
                              DO UPDATE SET decision = excluded.decision""", (repository, name, decision))
        return {"repository": repository, "decisions": self.project_decisions(repository)}

    def snooze(self, channel: str, until: float) -> None:
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO contact_snooze VALUES (?, ?) ON CONFLICT (channel)
                          DO UPDATE SET until = excluded.until""", (channel, until))

    def snoozed(self, channel: str, now: float) -> bool:
        with closing(self.connect()) as db:
            return db.execute("SELECT 1 FROM contact_snooze WHERE channel = ? AND until > ?",
                              (channel, now)).fetchone() is not None

    def recover_interrupted(self) -> int:
        """Quarantine abandoned jobs while the caller holds the worker lock."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE jobs SET publication_active = 0 WHERE status <> 'ready_for_pr'")
            for row in db.execute("""SELECT id FROM jobs WHERE requested_action IS NOT NULL
                                     AND publication_active = 0""").fetchall():
                job = self.read_job(db, row["id"])
                if job["status"] != "pr_created":
                    self.apply_control(db, job, job["requested_action"], job["control_reason"])
                    self.refresh_delegation(db, job["delegation_id"])
                else:
                    db.execute("UPDATE jobs SET requested_action = NULL WHERE id = ?", (job["id"],))
            delegations = db.execute("SELECT DISTINCT delegation_id FROM jobs WHERE status = 'running'").fetchall()
            count = db.execute(
                """UPDATE jobs SET status = 'paused', last_error = 'interrupted_worker', finished_at = ?
                   WHERE status = 'running'""",
                (datetime.now(UTC).isoformat(timespec="seconds"),),
            ).rowcount
            for (identifier,) in delegations:
                self.refresh_delegation(db, identifier)
            return count

    def retry_interrupted_publication(self) -> None:
        """Allow one reconciliation pass after a service start for verified commits."""
        with closing(self.connect()) as db, db:
            db.execute(
                """UPDATE backlog_plans SET supervisor_error = NULL
                   WHERE supervisor_error = 'github_transport_error' AND EXISTS (
                       SELECT 1 FROM jobs WHERE jobs.delegation_id = backlog_plans.delegation_id
                       AND jobs.status = 'ready_for_pr' AND jobs.last_error = 'github_transport_error'
                   )""",
            )

    def runtime_hold(self) -> str | None:
        with closing(self.connect()) as db:
            row = db.execute("SELECT reason FROM runtime_hold WHERE id = 1").fetchone()
        return row["reason"] if row else None

    def clear_runtime_hold(self) -> str | None:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT reason FROM runtime_hold WHERE id = 1").fetchone()
            if row:
                db.execute("DELETE FROM runtime_hold WHERE id = 1")
                db.execute("UPDATE backlog_plans SET supervisor_error = NULL WHERE supervisor_error IN ('auth_required', 'limit_reached')")
        return row["reason"] if row else None

    def supervisor_error(self, delegation_id: str, code: str) -> None:
        with closing(self.connect()) as db, db:
            db.execute("UPDATE backlog_plans SET supervisor_error = ? WHERE delegation_id = ?", (code, delegation_id))
            if code in {"auth_required", "limit_reached"}:
                db.execute(
                    "INSERT INTO runtime_hold (id, reason) VALUES (1, ?) ON CONFLICT (id) DO UPDATE SET reason = excluded.reason",
                    (code,),
                )

    def lease_event(self, delegation_id: str, *, acquired: bool) -> None:
        now = datetime.now(UTC).isoformat(timespec="microseconds")
        with closing(self.connect()) as db, db:
            if acquired:
                db.execute("UPDATE backlog_plans SET lease_acquired_at = ?, lease_released_at = NULL WHERE delegation_id = ?",
                           (now, delegation_id))
            else:
                db.execute("UPDATE backlog_plans SET lease_released_at = ? WHERE delegation_id = ?", (now, delegation_id))

    def delegations(self) -> list[dict]:
        with closing(self.connect()) as db:
            rows = db.execute("""SELECT delegations.id, repository, status, created_at, supervisor_error
                                 FROM delegations LEFT JOIN backlog_plans ON backlog_plans.delegation_id = delegations.id
                                 ORDER BY delegations.rowid DESC LIMIT 30""").fetchall()
            return [dict(row) for row in rows]

    def status(self, delegation_id: str) -> dict:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            return self.read(db, delegation_id)

    def job(self, job_id: str) -> dict:
        with closing(self.connect()) as db:
            return self.read_job(db, job_id)

    def update_job(self, job_id: str, expected: str, status: str, **fields: str | None) -> dict:
        if fields.keys() - JOB_FIELDS or status not in JOB_TRANSITIONS.get(expected, ()):
            raise ValueError("Invalid job update")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            fields["status"] = status
            if expected == "queued" and status == "running":
                fields["started_at"] = datetime.now(UTC).isoformat(timespec="microseconds")
            if status in {"pr_created", "paused", "failed"}:
                fields["finished_at"] = datetime.now(UTC).isoformat(timespec="microseconds")
            columns = ", ".join("started_at = COALESCE(started_at, ?)" if column == "started_at" else f"{column} = ?"
                                for column in fields)
            changed = db.execute(
                f"UPDATE jobs SET {columns} WHERE id = ? AND status = ?", (*fields.values(), job_id, expected),
            )
            if changed.rowcount != 1:
                raise ControlError("job_state_conflict", "Job is no longer in the expected state")
            job = self.read_job(db, job_id)
            self.refresh_delegation(db, job["delegation_id"])
            return job

    @staticmethod
    def refresh_delegation(db: sqlite3.Connection, delegation_id: str) -> None:
        statuses = {row[0] for row in db.execute(
            "SELECT status FROM jobs WHERE delegation_id = ?", (delegation_id,),
        )}
        delegation_status = next(
            (state for state in ("running", "ready_for_pr", "queued", "awaiting_clarification", "waiting_dependency", "paused", "failed", "canceled")
             if state in statuses),
            "completed",
        )
        db.execute("UPDATE delegations SET status = ? WHERE id = ?", (delegation_status, delegation_id))

    @staticmethod
    def read_job(db: sqlite3.Connection, job_id: str) -> dict:
        row = db.execute(
            """SELECT jobs.*, delegations.repository, delegations.constraints_text AS constraints
               FROM jobs JOIN delegations ON jobs.delegation_id = delegations.id WHERE jobs.id = ?""",
            (job_id,),
        ).fetchone()
        if row is None:
            raise ControlError("not_found", "Job was not found")
        return dict(row)

    def backlog(self, delegation_id: str, policy: str) -> dict:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO backlog_plans (delegation_id, policy) VALUES (?, ?)", (delegation_id, policy))
            plan = db.execute("SELECT * FROM backlog_plans WHERE delegation_id = ?", (delegation_id,)).fetchone()
            if plan["policy"] != policy:
                raise ControlError("backlog_policy_conflict", "The delegation already has a different approved execution policy")
            return dict(plan)

    def record_manager(self, delegation_id: str, session: str) -> None:
        with closing(self.connect()) as db, db:
            changed = db.execute(
                """UPDATE backlog_plans SET manager_session = ?
                   WHERE delegation_id = ? AND (manager_session IS NULL OR manager_session = ?)""",
                (session, delegation_id, session),
            )
            if changed.rowcount != 1:
                raise ControlError("manager_session_mismatch", "Delegation already has a different manager session")

    def save_schedule(self, delegation_id: str, schedule: str) -> None:
        with closing(self.connect()) as db, db:
            changed = db.execute(
                "UPDATE backlog_plans SET schedule = ? WHERE delegation_id = ? AND schedule IS NULL AND manager_session IS NOT NULL",
                (schedule, delegation_id),
            )
            if changed.rowcount != 1:
                raise ControlError("schedule_conflict", "Could not persist this manager schedule")

    def blocker(self, job_id: str, session: str, question: dict) -> dict:
        question = validate_question(question)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            job = self.read_job(db, job_id)
            if job["status"] != "running" or job["session_id"] != session or not job["base_sha"]:
                raise ControlError("worker_session_mismatch", "Only the current running worker can submit its blocker")
            db.execute("UPDATE clarifications SET status = 'applied' WHERE job_id = ? AND status = 'answered' AND manager_confirmed = 1",
                       (job_id,))
            identifier = uuid4().hex
            db.execute("INSERT INTO clarifications (id, job_id, session_id, payload, status) VALUES (?, ?, ?, ?, 'pending_review')",
                       (identifier, job_id, session, json.dumps(question)))
            db.execute("UPDATE jobs SET status = 'awaiting_clarification' WHERE id = ?", (job_id,))
            self.refresh_delegation(db, job["delegation_id"])
            return self.read_job(db, job_id)

    def questions(self, delegation_id: str) -> list[dict]:
        with closing(self.connect()) as db:
            rows = db.execute(
                """SELECT clarifications.* FROM clarifications JOIN jobs ON jobs.id = clarifications.job_id
                   WHERE jobs.delegation_id = ? ORDER BY clarifications.rowid""", (delegation_id,),
            )
            return [self.question_data(row) for row in rows]

    def question(self, clarification_id: str) -> dict:
        with closing(self.connect()) as db:
            return self.read_question(db, clarification_id)

    def latest_question(self, job_id: str) -> dict | None:
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM clarifications WHERE job_id = ? ORDER BY rowid DESC LIMIT 1", (job_id,)).fetchone()
            return self.question_data(row) if row else None

    @staticmethod
    def question_data(row: sqlite3.Row) -> dict:
        result = dict(row)
        result.pop("contact_finished")
        result.update(json.loads(result.pop("payload")))
        return result

    @staticmethod
    def read_question(db: sqlite3.Connection, clarification_id: str) -> dict:
        row = db.execute("SELECT * FROM clarifications WHERE id = ?", (clarification_id,)).fetchone()
        if row is None:
            raise ControlError("not_found", "Clarification was not found")
        return Store.question_data(row)

    def expose_question(self, clarification_id: str, text: str) -> None:
        with closing(self.connect()) as db, db:
            changed = db.execute(
                """UPDATE clarifications SET manager_question = ?, reviewed_at = ?, status = 'awaiting_answer'
                   WHERE id = ? AND status = 'pending_review'""",
                (text, datetime.now(UTC).timestamp(), clarification_id),
            )
            if changed.rowcount != 1:
                raise ControlError("clarification_conflict", "Clarification is no longer pending manager review")

    def answer(self, clarification_id: str, job_id: str, session: str, choice: str) -> dict:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            question = self.read_question(db, clarification_id)
            job = self.read_job(db, job_id)
            if question["job_id"] != job_id or question["session_id"] != session or job["session_id"] != session:
                raise ControlError("clarification_scope_mismatch", "Answer does not match the blocker, job, and worker session")
            approved = matching_choice(question["options"], choice)
            if question["status"] in {"answered", "applied"}:
                if question["choice"] != approved:
                    raise ControlError("clarification_conflict", "A different confirmed answer is already recorded")
                return {"accepted": False, "clarification": question}
            if question["status"] != "awaiting_answer" or job["status"] != "awaiting_clarification":
                raise ControlError("clarification_conflict", "The manager has not opened this blocker for answers")

            confirmed_at = datetime.now(UTC).isoformat(timespec="seconds")
            db.execute("UPDATE clarifications SET status = 'answered', choice = ?, confirmed_at = ? WHERE id = ?",
                       (approved, confirmed_at, clarification_id))
            db.execute("UPDATE jobs SET status = 'queued' WHERE id = ?", (job_id,))
            self.refresh_delegation(db, job["delegation_id"])
            return {"accepted": True, "clarification": self.read_question(db, clarification_id)}

    def manager_confirm_answer(self, clarification_id: str, choice: str) -> None:
        with closing(self.connect()) as db, db:
            changed = db.execute(
                "UPDATE clarifications SET manager_confirmed = 1 WHERE id = ? AND status = 'answered' AND choice = ?",
                (clarification_id, choice),
            )
            if changed.rowcount != 1:
                raise ControlError("clarification_conflict", "Manager confirmation does not match the saved human answer")

    def apply_answer(self, clarification_id: str, job_id: str, session: str) -> None:
        with closing(self.connect()) as db, db:
            changed = db.execute(
                """UPDATE clarifications SET status = 'applied' WHERE id = ? AND job_id = ? AND session_id = ?
                   AND status = 'answered' AND manager_confirmed = 1""", (clarification_id, job_id, session),
            )
            if changed.rowcount != 1:
                raise ControlError("clarification_conflict", "The resumed worker did not match the confirmed answer")

    @staticmethod
    def read(db: sqlite3.Connection, delegation_id: str) -> dict:
        row = db.execute(
            """SELECT delegations.id, repository, constraints_text AS constraints, status, created_at, supervisor_error,
                      COALESCE(json_extract(contact_approval, '$.mode'), 'local') AS contact
               FROM delegations LEFT JOIN backlog_plans ON backlog_plans.delegation_id = delegations.id
               WHERE delegations.id = ?""", (delegation_id,),
        ).fetchone()
        if row is None:
            raise ControlError("not_found", "Delegation was not found")
        jobs = db.execute("""SELECT id, issue_number, status, session_id, worktree, branch, base_branch, head_sha,
                            tests, pr_url, last_error, started_at, finished_at, resume_run_id,
                            requested_action, control_reason, priority_override, retry_count, retry_at,
                            (SELECT id FROM clarifications WHERE job_id = jobs.id ORDER BY rowid DESC LIMIT 1) AS clarification_id,
                            (SELECT contact_status FROM clarifications WHERE job_id = jobs.id
                             ORDER BY rowid DESC LIMIT 1) AS contact_status
                            FROM jobs WHERE delegation_id = ? ORDER BY position""",
                          (delegation_id,))
        return {**dict(row), "jobs": [dict(job) for job in jobs]}
