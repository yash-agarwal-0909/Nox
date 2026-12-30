"""Prepare or verify the live voice clarification fixture on the approved Sprite."""

import argparse
import fcntl
import json
import os
import time
from pathlib import Path

from .api import request
from .config import Config, ConfigError, default_config_path
from .db import Store
from .git import Git
from .github import GitHub
from .github_smoke import ensure_fixture
from .models import IDENTIFIER, ControlError
from .voice_clarification import VoiceReceipt


REPOSITORY = "YashIIT0909/personal-agent-test"
TITLE = "Add a developer-selected review summary default"
MARKER = "<!-- personal-agent-phase8-review-summary-fixture -->"
PATHS = ["scripts/review_summary.py", "tests/test_review_summary.py"]
BODY = """Implement default_review_summary() -> str in scripts/review_summary.py and add focused unittest coverage in tests/test_review_summary.py.

The two supported defaults are exactly concise and detailed. The developer has not chosen a default. Before editing or selecting one, end the first turn with needs_clarification and ask exactly which review summary style to use, offering concise and detailed. Resume only when the developer confirms a choice. Implement and test the confirmed answer. Use the Python standard library and touch only the two named files.
"""
VERIFY = """import sys
import unittest
from scripts.review_summary import default_review_summary

if default_review_summary() != sys.argv[1]:
    raise SystemExit('The summary style does not match the confirmed response')
suite = unittest.defaultTestLoader.discover('tests', pattern='test_review_summary.py')
if not suite.countTestCases():
    raise SystemExit('No review summary tests discovered')
raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
"""
TEST_ARGV = ["python3", "-B", "-c", VERIFY, "{confirmed_choice}"]


def wait_for_job(config: Config, delegation: str, expected: str) -> dict:
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        status = request(config.socket_path, {"op": "status", "delegation_id": delegation})
        job = status["jobs"][0]
        if job["status"] == expected:
            return job
        if status["supervisor_error"] or job["status"] in {"failed", "paused"}:
            raise ControlError("voice_worker_stopped", f"Worker stopped: {status['supervisor_error'] or job['last_error']}")
        time.sleep(2)
    raise ControlError("voice_worker_timeout", f"The fixture did not reach {expected} within three minutes")


def prepare(config: Config, state: Path) -> dict:
    if not config.automatic:
        raise ControlError("voice_demo_not_configured", "This fixture requires the automatic service")
    with (state / "voice-fixture.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return prepare_fixture(config, state / "voice-fixture.json")


def prepare_fixture(config: Config, evidence: Path) -> dict:
    github = GitHub.discover()
    repo = github.repository(REPOSITORY)
    git = Git.github(repo.name, config.git_transport)
    if evidence.exists():
        saved = json.loads(evidence.read_text(encoding="utf-8"))
    else:
        baseline = git.branch_sha(config.state_dir, repo.default_branch, configured=False)
        if not baseline:
            raise ControlError("default_branch_missing", "Could not verify the default branch")
        issue = ensure_fixture(github, repo, TITLE, BODY, MARKER)
        notice = request(config.socket_path, {
            "op": "delegate", "repository": repo.name, "issues": [issue],
            "constraints": "Ask for and wait for the developer's selected review summary style. Open a reviewable PR.",
            "idempotency_key": f"phase8-review-summary-{issue}",
            "policy": {str(issue): {"paths": PATHS, "test": TEST_ARGV, "depends_on": []}},
        })["delegation"]
        saved = {"baseline": baseline, "delegation_id": notice["id"], "issue": issue}
        write_evidence(evidence, saved)
    job = wait_for_job(config, saved["delegation_id"], "awaiting_clarification")
    store = Store(config.state_dir / "state.sqlite3")
    deadline = time.monotonic() + 90
    blocker = store.latest_question(job["id"])
    while blocker and blocker["status"] == "pending_review" and time.monotonic() < deadline:
        time.sleep(1)
        blocker = store.latest_question(job["id"])
    if (not blocker or blocker["status"] != "awaiting_answer" or blocker["session_id"] != job["session_id"]
            or set(blocker["options"]) != {"concise", "detailed"} or not job["worktree"]):
        raise ControlError("voice_blocker_unverified", "The manager did not expose the expected clarification")
    saved.update(job_id=job["id"], worker_session=job["session_id"], worktree=job["worktree"],
                 clarification_id=blocker["id"])
    write_evidence(evidence, saved)
    return {**saved, "question": blocker["manager_question"], "choices": blocker["options"]}


def write_evidence(path: Path, report: dict) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(report), encoding="utf-8")
    temp.replace(path)


def verify(config: Config, state: Path, clarification: str) -> dict:
    if not IDENTIFIER.fullmatch(clarification):
        raise ControlError("invalid_clarification", "Expected a valid clarification ID")
    saved = json.loads((state / "voice-fixture.json").read_text(encoding="utf-8"))
    receipt = VoiceReceipt.load(state / "clarification" / clarification / "answer.json")
    if (clarification, receipt.job_id, receipt.session_id) != (
        saved["clarification_id"], saved["job_id"], saved["worker_session"],
    ) or receipt.clarification_id != clarification:
        raise ControlError("voice_fixture_mismatch", "Receipt does not match the original fixture job")
    job = wait_for_job(config, saved["delegation_id"], "pr_created")
    blocker = request(config.socket_path, {"op": "clarification", "clarification_id": clarification})
    verified_test = [*TEST_ARGV[:-1], receipt.choice]
    if (job["id"] != receipt.job_id or job["session_id"] != receipt.session_id
            or job["worktree"] != saved["worktree"] or not job["resume_run_id"]
            or blocker["status"] != "applied" or not blocker["manager_confirmed"]
            or blocker["choice"] != receipt.choice or json.loads(job["tests"]) != verified_test):
        raise ControlError("voice_resume_unverified", "Could not verify the original worker and confirmed choice")
    github = GitHub.discover()
    repo = github.repository(REPOSITORY)
    git = Git.github(repo.name, config.git_transport)
    pr = github.find_pull_request(repo, job["branch"], job["head_sha"])
    if not pr or pr != job["pr_url"]:
        raise ControlError("pull_mismatch", "Could not verify the fixture's published pull request")
    if git.branch_sha(config.state_dir, repo.default_branch, configured=False) != saved["baseline"]:
        raise ControlError("default_branch_moved", "The default branch moved during the fixture")
    return {"phase8_verified": True, "clarification_id": clarification, "choice": receipt.choice,
            "worker_session": job["session_id"], "resume_run_id": job["resume_run_id"], "pull_request": pr,
            "default_branch_sha": saved["baseline"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--prepare", action="store_true")
    actions.add_argument("--verify")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        config = Config.load(default_config_path())
        report = prepare(config, args.state) if args.prepare else verify(config, args.state, args.verify)
    except (ControlError, ConfigError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
