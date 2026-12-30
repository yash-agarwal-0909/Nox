"""Exercise the two-step text clarification workflow on a developer-owned Sprite."""

import argparse
import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from .adapters.codex import CodexRuntime, RuntimeFailure
from .adapters.fake import FakeRuntime
from .api import ControlAPI, request
from .backlog import Backlog
from .config import Config, valid_repository
from .db import Store
from .git import Git
from .github import GitHub
from .github_smoke import ensure_fixture
from .models import ControlError
from .worker import worker_lock


TITLE = "Add a developer-selected notification default"
PATHS = ["scripts/notification_preference.py", "tests/test_notification_preference.py"]
BODY = """Implement `default_notification_channel() -> str` in `scripts/notification_preference.py` and add focused unittest coverage in `tests/test_notification_preference.py`.

The only supported defaults are exactly `email` and `in-app`. This issue explicitly requires the developer to choose the default. No choice has been made. Before implementing the default, end the first turn with `needs_clarification` and present exactly those two options. Resume only after an explicit developer response, then implement and test that response. The code only returns a string. It does not send a notification. Touch only the two files above. Use the Python standard library.
"""
VERIFY_SOURCE = """import sys
import unittest
from scripts.notification_preference import default_notification_channel

if default_notification_channel() != sys.argv[1]:
    raise SystemExit('The implementation does not match the confirmed channel')
suite = unittest.defaultTestLoader.discover('tests', pattern='test_notification_preference.py')
if suite.countTestCases() < 1:
    raise SystemExit('No notification preference tests discovered')
raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
"""


def policy(number: int) -> dict:
    return {str(number): {"paths": PATHS, "test": ["python3", "-B", "-c", VERIFY_SOURCE, "{confirmed_choice}"], "depends_on": []}}


@contextmanager
def control_service(config: Config, path: Path):
    process = subprocess.Popen([sys.executable, "-m", "personal_agent.main", "--config", str(path)],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise ControlError("control_service_failed", "The local control service exited before readiness")
            try:
                if request(config.socket_path, {"op": "health"}, timeout=2)["ready"]:
                    break
            except ControlError as exc:
                if exc.code != "service_unavailable":
                    raise
            time.sleep(0.2)
        else:
            raise ControlError("control_service_timeout", "The local control service did not become ready")
        yield
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def start_smoke(config: Config, store: Store, github: GitHub, repository, scheduler: Backlog) -> dict:
    number = ensure_fixture(github, repository, TITLE, BODY, "<!-- personal-agent-phase5-notification-fixture -->")
    api = ControlAPI(config, store, FakeRuntime())
    delegation = api.dispatch({
        "op": "delegate", "repository": repository.name, "issues": [number],
        "constraints": "Wait for the developer to explicitly select email or in-app before implementing the default.",
        "idempotency_key": f"phase5-live-{number}",
    })["delegation"]
    job_id = delegation["jobs"][0]["id"]
    print(json.dumps({"issue": number, "delegation_id": delegation["id"], "job_id": job_id}), flush=True)
    report = scheduler.run(delegation["id"], policy(number))
    job = store.job(job_id)
    blocker = store.latest_question(job_id)
    if (report["failures"] or job["status"] != "awaiting_clarification" or not job["session_id"]
            or not job["worktree"] or job["pr_url"] is not None or not blocker
            or blocker["status"] != "awaiting_answer" or blocker["session_id"] != job["session_id"]
            or set(blocker["options"]) != {"email", "in-app"}):
        print(json.dumps(report, indent=2), file=sys.stderr)
        raise ControlError("blocker_not_verified", "Expected an assessed worker blocker with the two approved choices")
    return {"step": "awaiting_answer", "manager_session": report["manager_session"],
            "worker_session": job["session_id"], "worktree": job["worktree"], "clarification": blocker}


def answer_smoke(config: Config, store: Store, github: GitHub, repository, scheduler: Backlog,
                 config_path: Path, args: argparse.Namespace) -> dict:
    original = store.job(args.job)
    if original["repository"].lower() != repository.name.lower():
        raise ControlError("clarification_scope_mismatch", "Job is outside the selected repository")
    git = Git.github(repository.name, config.git_transport)
    baseline = git.branch_sha(config.state_dir, repository.default_branch, configured=False)
    if baseline is None:
        raise ControlError("default_branch_missing", "The default branch could not be verified")
    with control_service(config, config_path):
        answer = request(config.socket_path, {"op": "answer", "clarification_id": args.answer,
                         "job_id": args.job, "session_id": args.session, "choice": args.choice, "confirmed": args.confirm})
    canonical = answer["clarification"]["choice"]
    print(json.dumps({"step": "answer_recorded", "accepted": answer["accepted"], "choice": canonical,
                      "clarification_id": args.answer}), flush=True)
    report = scheduler.run(original["delegation_id"], policy(original["issue_number"]))
    final = store.job(args.job)
    history = store.question(args.answer)
    if (report["failures"] or final["status"] != "pr_created" or final["session_id"] != args.session
            or final["worktree"] != original["worktree"] or not final["resume_run_id"] or not final["pr_url"]
            or history["status"] != "applied" or not history["manager_confirmed"]):
        print(json.dumps(report, indent=2), file=sys.stderr)
        raise ControlError("resume_not_verified", "The confirmed answer did not produce a verified PR through the original worker")
    if github.find_pull_request(repository, final["branch"], final["head_sha"]) != final["pr_url"]:
        raise ControlError("pull_mismatch", "Could not verify the recorded pull request")
    if git.branch_sha(config.state_dir, repository.default_branch, configured=False) != baseline:
        raise ControlError("default_branch_moved", "The default branch moved while the answer was applied")
    return {"step": "completed", "clarification_id": args.answer, "confirmed_choice": canonical,
            "manager_session": report["manager_session"], "resumed_worker_session": final["session_id"],
            "resume_run_id": final["resume_run_id"], "worktree": final["worktree"], "head_sha": final["head_sha"],
            "verified_test_argv": json.loads(final["tests"]), "pull_request": final["pr_url"],
            "default_branch_sha": baseline, "text_clarification_verified": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--repo", required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo", action="store_true", help="Approve creating or reusing one clarification demo issue")
    group.add_argument("--answer", metavar="CLARIFICATION_ID")
    parser.add_argument("--job")
    parser.add_argument("--session")
    parser.add_argument("--choice", choices=("email", "in-app"))
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args(argv)
    if args.answer and not (args.job and args.session and args.choice and args.confirm):
        parser.error("Answer requires --job, --session, --choice, and --confirm")
    if not valid_repository(args.repo):
        parser.error("Expected an approved GitHub OWNER/REPO")
    os.umask(0o077)
    state = args.root.parent / "state"
    state.mkdir(mode=0o700, exist_ok=True)
    config = Config(state, "codex")
    config_path = args.root / "config.toml"
    config_path.write_text(f"state_dir = {json.dumps(str(state), ensure_ascii=False)}\n"
                           "runtime = 'codex'\n", encoding="utf-8")
    store = Store(state / "state.sqlite3")
    try:
        with worker_lock(config):
            store.migrate()
            github = GitHub.discover()
            repository = github.repository(args.repo)
            scheduler = Backlog(config, store, github, CodexRuntime(timeout=300))
            if args.demo:
                report = start_smoke(config, store, github, repository, scheduler)
            else:
                report = answer_smoke(config, store, github, repository, scheduler, config_path, args)
    except (ControlError, RuntimeFailure, OSError) as exc:
        print(f"Phase 5 smoke: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
