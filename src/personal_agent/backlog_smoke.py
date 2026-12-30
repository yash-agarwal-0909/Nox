"""Verify serial manager execution and a blocked prerequisite on an existing Sprite."""

import argparse
import fcntl
import hashlib
import json
import os
import sys
from pathlib import Path

from .adapters.codex import CodexRuntime, RuntimeFailure
from .adapters.fake import FakeRuntime
from .api import ControlAPI
from .backlog import Backlog, parse_policy, read_json
from .config import Config, valid_repository
from .db import Store
from .git import Git
from .github import GitHub, Repository
from .github_smoke import ensure_fixture
from .models import ControlError
from .worker import worker_lock


def demo_policy(github: GitHub, repository: Repository) -> dict:
    policies = {}

    def fixture(title: str, stem: str, description: str, deps: list[int]) -> int:
        paths = [f"scripts/{stem}.py", f"tests/test_{stem}.py"]
        command = ["python3", "-B", "-m", "unittest", "discover", "-s", "tests", "-p", f"test_{stem}.py", "-v"]
        body = (f"{description}\n\nAdd focused unittest coverage. Touch only `{paths[0]}` and `{paths[1]}`. "
                "Use Python's standard library. Leave the changes for the supervisor to verify and publish.")
        number = ensure_fixture(github, repository, title, body, f"<!-- personal-agent-phase4-{stem}-fixture -->")
        policies[str(number)] = {"paths": paths, "test": command, "depends_on": deps}
        return number

    label = fixture(
        "Add a label normalization helper", "label_slug",
        "Implement `normalize_label(label: str) -> str`. Trim surrounding whitespace, turn each whitespace run "
        "into one hyphen, and lowercase the result. For example, ` Help Wanted ` returns `help-wanted`. "
        "Raise `ValueError` for blank input. This issue is independent of other work.", [],
    )
    fixture(
        "Add a branch display name helper", "branch_display_name",
        "Implement `branch_display_name(branch: str) -> str`. Take the last slash-separated component, replace "
        "runs of hyphens or underscores with one space, trim it, and capitalize the first character. "
        "For example, `feature/add-tests` returns `Add tests`. Raise `ValueError` for a blank resulting name. "
        "This issue is independent of other work.", [],
    )
    fixture(
        "Add a prefixed label helper", "label_prefix",
        f"Prerequisite: #{label}. Wait until the prerequisite changes are on the default branch. "
        "Implement `prefixed_label(prefix: str, label: str) -> str` by calling `normalize_label` from "
        "`scripts.label_slug` on both arguments and returning the normalized values joined by a colon.", [label],
    )
    return policies


def fixture_roles(raw_policy: object) -> tuple[set[int], int]:
    if not isinstance(raw_policy, dict) or len(raw_policy) != 3 or any(not key.isdecimal() for key in raw_policy):
        raise ControlError("invalid_phase4_fixture", "The live test needs exactly three approved issue policies")
    policies = parse_policy(raw_policy, {int(key) for key in raw_policy})
    independent = {number for number, policy in policies.items() if policy.dependencies == ()}
    dependent = set(policies) - independent
    if len(independent) != 2 or len(dependent) != 1:
        raise ControlError("invalid_phase4_fixture", "Specify two independent issues and one dependent issue")
    held, = dependent
    required = policies[held].dependencies
    if not required or not set(required) <= independent:
        raise ControlError("invalid_phase4_fixture", "The dependent issue must require one of the independent issues")
    return independent, held


def smoke(root: Path, repository: str, raw_policy: object | None) -> dict:
    if not valid_repository(repository):
        raise ControlError("invalid_repository", "Expected an authorized OWNER/REPO")
    state = root.parent / "state"
    state.mkdir(mode=0o700, exist_ok=True)
    config = Config(state, "codex")
    store = Store(state / "state.sqlite3")
    with worker_lock(config):
        store.migrate()
        github = GitHub.discover()
        repo = github.repository(repository)
        if raw_policy is None:
            raw_policy = demo_policy(github, repo)
        independent, held = fixture_roles(raw_policy)
        issues = sorted((*independent, held))
        policy_file = root / "approved-policy.json"
        policy_file.write_text(json.dumps(raw_policy, indent=2), encoding="utf-8")
        git = Git.github(repo.name, config.git_transport)
        default_tip = git.branch_sha(root, repo.default_branch, configured=False)
        if default_tip is None:
            raise ControlError("default_branch_missing", "The default branch was not found through native Git")
        key = hashlib.sha256(json.dumps(issues).encode()).hexdigest()[:24]
        api = ControlAPI(config, store, FakeRuntime())
        delegation_id = api.dispatch({
            "op": "delegate", "repository": repository, "issues": issues,
            "constraints": "Work serially. Open separate PRs and wait for prerequisite changes on the default branch.",
            "idempotency_key": f"phase4-live-{key}",
        })["delegation"]["id"]
        print(json.dumps({"repository": repo.name, "delegation_id": delegation_id, "issues": issues,
                          "dependent_issue": held, "default_branch_before": default_tip}), flush=True)
        report = Backlog(config, store, github, CodexRuntime(timeout=300)).run(delegation_id, raw_policy)

        if report["failures"]:
            print(json.dumps(report, indent=2), file=sys.stderr)
            raise ControlError("backlog_failed", "One or more jobs failed during the live backlog test")
        jobs = {job["issue_number"]: job for job in report["delegation"]["jobs"]}
        if jobs[held]["status"] != "waiting_dependency" or jobs[held]["session_id"] is not None:
            raise ControlError("dependency_not_held", "Dependent issue was not held before worker execution")
        completed = [jobs[number] for number in independent]
        for job in completed:
            if job["status"] != "pr_created" or not all(job[field] for field in (
                "session_id", "branch", "worktree", "head_sha", "pr_url", "started_at", "finished_at", "tests",
            )):
                raise ControlError("incomplete_backlog", "Both independent jobs must produce verified PRs")
            if github.find_pull_request(repo, job["branch"], job["head_sha"]) != job["pr_url"]:
                raise ControlError("pull_mismatch", "GitHub did not confirm a recorded worker PR")
        for field in ("session_id", "branch", "worktree", "pr_url"):
            if completed[0][field] == completed[1][field]:
                raise ControlError("shared_job_identity", "Independent jobs reused a session, worktree, branch, or PR")
        if report["manager_session"] in {job["session_id"] for job in completed} or not report["manager_session"]:
            raise ControlError("manager_session_mismatch", "Expected a separate, persisted manager session")
        completed.sort(key=lambda job: job["started_at"])
        if completed[0]["finished_at"] > completed[1]["started_at"]:
            raise ControlError("overlapping_workers", "Worker execution overlapped")
        if git.branch_sha(root, repo.default_branch, configured=False) != default_tip:
            raise ControlError("default_branch_moved", "Default branch moved during the backlog check")
        return {**report, "dependent_issue_held": held, "default_branch_sha": default_tip, "durable_backlog_verified": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--repo", required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo", action="store_true", help="Authorize creating or reusing three fixed demo issues")
    group.add_argument("--policy-json", help="Policy for three existing approved issues")
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        policy = None if args.demo else read_json(args.policy_json)
        if policy is None and not args.demo:
            raise ControlError("invalid_phase4_fixture", "Expected a policy for the approved issues")
        result = smoke(args.root, args.repo, policy)
    except (ControlError, RuntimeFailure, OSError) as exc:
        print(f"Phase 4 smoke: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
