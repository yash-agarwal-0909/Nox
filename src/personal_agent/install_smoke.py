"""Prepare and verify the normal-Codex detached delegation test on a Sprite."""

import argparse
import json
import os
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

from .api import request
from .config import Config, default_config_path, valid_repository
from .db import Store
from .git import Git
from .github import GitHub
from .github_smoke import ensure_fixture
from .installer import Layout, existing_manifest
from .models import IDENTIFIER, ControlError
from .setup import doctor


TITLE = "Add a priority tag formatter"
FILES = ["scripts/priority_tag.py", "tests/test_priority_tag.py"]
TEST = ["python3", "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_priority_tag.py", "-v"]
BODY = """Add `format_priority_tag(priority: int) -> str` in `scripts/priority_tag.py`.

Accept integer priorities from 1 through 5 and return `P1` through `P5`. Raise `ValueError` for out-of-range numbers and non-integer values, including booleans. Add focused unittest coverage in `tests/test_priority_tag.py`. Use Python's standard library and touch only those two files.
"""


def install_demo(root: Path, repository: str) -> dict:
    layout = Layout.current()
    command = ["bash", str(root / "install.sh"), "--register"]
    subprocess.run(command, stdin=subprocess.DEVNULL, check=True)
    first = existing_manifest(layout)
    subprocess.run(command, stdin=subprocess.DEVNULL, check=True)
    second = existing_manifest(layout)
    if first != second or not second.get("registered_revision"):
        raise ControlError("reinstall_mismatch", "Repeated installation changed the owned service or manifest")

    config = Config.load(layout.config)
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        result = doctor(config, connectors=False)
        if result["ready"]:
            break
        time.sleep(0.3)
    else:
        raise ControlError("service_not_ready", "Installed service did not pass readiness")
    diagnostics = doctor(config, connectors=True)
    if not diagnostics["ready"]:
        raise ControlError("doctor_failed", "Installed service could not verify the authorized GitHub repository")

    github = GitHub.discover()
    repo = github.repository(repository)
    issue = ensure_fixture(github, repo, TITLE, BODY, "<!-- personal-agent-phase6-priority-tag-fixture -->")
    git = Git.github(repo.name, config.git_transport)
    baseline = git.branch_sha(config.state_dir, repo.default_branch, configured=False)
    workspace = root / "codex-demo-workspace"
    git.run(root, "clone", "--no-tags", "--single-branch", "--branch", repo.default_branch, "--depth", "1", "--",
            git.url, str(workspace), timeout=90)
    git.verify_remote(workspace)
    if git.run(workspace, "status", "--porcelain", "-z"):
        raise ControlError("workspace_not_clean", "Expected a clean demo checkout")
    state = config.state_dir / "phase6-demo.json"
    evidence = {"repository": repo.name, "issue": issue, "service": second["service"], "default_branch": repo.default_branch,
                "baseline": baseline, "workspace": str(workspace), "reinstall_verified": True}
    state.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    prompt = (f"Delegate issue #{issue} in {repo.name} to my personal agent for background work. Open a reviewable PR. "
              f"I approve changes only to {FILES[0]} and {FILES[1]}. The approved independent test is "
              f"{' '.join(TEST)}. This issue is independent. Return the delegation ID as soon as it is queued.")
    return {**evidence, "doctor": diagnostics, "codex_prompt": prompt}


def verify(repository: str, identifier: str) -> dict:
    if IDENTIFIER.fullmatch(identifier) is None:
        raise ControlError("invalid_delegation", "Supply the delegation ID returned by Codex")
    config = Config.load(default_config_path())
    evidence = json.loads((config.state_dir / "phase6-demo.json").read_text(encoding="utf-8"))
    if repository.lower() != evidence["repository"].lower():
        raise ControlError("repository_mismatch", "Verification must use the original demo repository")
    report = request(config.socket_path, {"op": "status", "delegation_id": identifier})
    if (report["repository"].lower() != repository.lower() or len(report["jobs"]) != 1
            or report["jobs"][0]["issue_number"] != evidence["issue"]):
        raise ControlError("delegation_mismatch", "The delegation does not match the approved demo issue")
    job = report["jobs"][0]
    with closing(Store(config.state_dir / "state.sqlite3").connect()) as db:
        plan = db.execute("SELECT * FROM backlog_plans WHERE delegation_id = ?", (identifier,)).fetchone()
    print(json.dumps({"delegation": report, "lease_acquired_at": plan["lease_acquired_at"] if plan else None,
                      "lease_released_at": plan["lease_released_at"] if plan else None}, indent=2))
    if (job["status"] != "pr_created" or not plan or not plan["lease_acquired_at"] or not plan["lease_released_at"]
            or json.loads(job["tests"] or "null") != TEST or not job["session_id"]):
        raise ControlError("detached_run_pending", "Expected a finished job with passing tests and an acquired and released lease")
    github = GitHub.discover()
    repo = github.repository(repository)
    git = Git.github(repo.name, config.git_transport)
    if github.find_pull_request(repo, job["branch"], job["head_sha"]) != job["pr_url"]:
        raise ControlError("pull_mismatch", "The reported PR could not be verified on GitHub")
    if git.branch_sha(config.state_dir, repo.default_branch, configured=False) != evidence["baseline"]:
        raise ControlError("default_branch_moved", "The default branch moved during the detached demo")
    if git.run(Path(evidence["workspace"]), "status", "--porcelain", "-z"):
        raise ControlError("demo_checkout_changed", "The interactive checkout was changed during delegation")
    return {"phase6_verified": True, "pull_request": job["pr_url"], "worker_session": job["session_id"],
            "manager_session": plan["manager_session"], "lease_acquired_at": plan["lease_acquired_at"],
            "lease_released_at": plan["lease_released_at"], "default_branch_sha": evidence["baseline"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--repo", required=True)
    groups = parser.add_mutually_exclusive_group(required=True)
    groups.add_argument("--demo", action="store_true")
    groups.add_argument("--verify")
    args = parser.parse_args()
    if not valid_repository(args.repo):
        parser.error("Supply the approved GitHub OWNER/REPO")
    os.umask(0o077)
    try:
        report = install_demo(args.root, args.repo) if args.demo else verify(args.repo, args.verify)
    except (ControlError, OSError, subprocess.CalledProcessError) as exc:
        print(f"Phase 6 smoke: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
