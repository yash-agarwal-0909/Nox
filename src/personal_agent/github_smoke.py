"""Run the single-worker acceptance test on an explicitly authorized GitHub repository."""

import argparse
import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

from .adapters.fake import FakeRuntime
from .api import ControlAPI
from .config import Config, valid_repository
from .db import Store
from .git import Git
from .github import GitHub, Repository, repo_route
from .models import ControlError
from .worker import validate_paths


DEMO_TITLE = "Add a GitHub issue reference parser"
DEMO_MARKER = "<!-- personal-agent-phase3-issue-reference-fixture -->"
DEMO_PATHS = ["scripts/issue_reference.py", "tests/test_issue_reference.py"]
DEMO_TEST = ["python3", "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_issue_reference.py", "-v"]
DEMO_BODY = """Add `parse_issue_reference(value: str) -> int` in `scripts/issue_reference.py`.

Acceptance criteria
- Accept positive ASCII integers with an optional leading `#` and surrounding whitespace. For example, `42`, `#42`, and ` #42 ` all return `42`.
- Raise `ValueError` for an empty value, zero, negative values, non-ASCII digits, or malformed references such as `# 42`, `42.0`, and `##42`.
- Add focused unittest coverage in `tests/test_issue_reference.py`. Use no third-party dependencies. Touch only the two files named above.

Verification command: `python3 -B -m unittest discover -s tests -p 'test_issue_reference.py' -v`
"""


def demo_issue(github: GitHub, repository: Repository) -> int:
    return ensure_fixture(github, repository, DEMO_TITLE, DEMO_BODY, DEMO_MARKER)


def ensure_fixture(github: GitHub, repository: Repository, title: str, description: str, marker: str) -> int:
    route = f"{repo_route(repository.name)}/issues"
    for page in range(1, 4):
        items = github.request("GET", f"{route}?state=all&per_page=100&page={page}")
        if not isinstance(items, list):
            raise ControlError("invalid_github_response", "GitHub did not return an issue list")
        for item in items:
            body = item.get("body") if isinstance(item, dict) else None
            if isinstance(body, str) and marker in body and "pull_request" not in item:
                if item.get("title") != title or body != description + "\n" + marker:
                    raise ControlError("demo_issue_changed", "The existing demo issue differs from the approved fixture")
                number = item.get("number")
                if type(number) is int and number > 0:
                    return number
                raise ControlError("invalid_issue", "The existing demo issue has no valid number")
        if len(items) < 100:
            break
    else:
        raise ControlError("issue_scan_limit", "Could not check existing issues for a duplicate. Supply an issue number.")

    created = github.object_request("POST", route, {"title": title, "body": description + "\n" + marker})
    number = created.get("number")
    if type(number) is not int or number <= 0:
        raise ControlError("invalid_issue", "GitHub did not confirm the new issue number")
    return number


def smoke(root: Path, repo: str, selector: str, paths: list[str], command: list[str]) -> dict:
    if not valid_repository(repo):
        raise ControlError("invalid_repository", "Expected an authorized OWNER/REPO")
    use_demo = selector == "--create-demo"
    if not use_demo and (not selector.isascii() or not selector.isdecimal() or len(selector) > 19 or not 0 < int(selector) < 1 << 63):
        raise ControlError("invalid_issue", "Provide an approved issue number or explicitly authorize --create-demo")
    if use_demo and (paths or command):
        raise ControlError("invalid_demo_options", "The approved demo has fixed paths and test argv")
    if use_demo:
        paths, command = DEMO_PATHS, DEMO_TEST
    validate_paths(paths)
    if not command:
        raise ControlError("missing_test_command", "Provide the approved test argv after --")

    state = root.parent / "state"
    state.mkdir(mode=0o700, exist_ok=True)
    config = Config(state, "codex")
    config_path = root / "config.toml"
    config_path.write_text(f"state_dir = {json.dumps(str(state), ensure_ascii=False)}\n"
                           "runtime = 'codex'\n", encoding="utf-8")
    store = Store(state / "state.sqlite3")
    store.migrate()
    github = GitHub.discover()
    repository = github.repository(repo)
    if use_demo:
        with (state / "demo-issue.lock").open("a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            number = demo_issue(github, repository)
    else:
        number = int(selector)
    github.issue(repository, number)
    git = Git.github(repository.name, config.git_transport)
    before = git.branch_sha(root, repository.default_branch, configured=False)
    if before is None:
        raise ControlError("default_branch_missing", "The default branch was not found through native Git")

    payload = {
        "op": "delegate", "repository": repo, "issues": [number],
        "constraints": "Open one reviewable PR in this repository. Do not merge or deploy.",
        "idempotency_key": f"phase3-live-{number}",
    }
    api = ControlAPI(config, store, FakeRuntime())
    delegation = api.dispatch(payload)["delegation"]
    job_id = delegation["jobs"][0]["id"]
    print(json.dumps({"repository": repository.name, "issue": number, "job_id": job_id,
                      "default_branch_before": before}, indent=2), flush=True)
    worker = [sys.executable, "-m", "personal_agent.worker", "--config", str(config_path), "--job", job_id]
    for path in paths:
        worker.extend(("--allow-path", path))
    result = subprocess.run([*worker, "--", *command], stdin=subprocess.DEVNULL, check=False)
    job = store.job(job_id)
    if result.returncode or job["status"] != "pr_created" or not job["pr_url"] or not job["session_id"]:
        print(json.dumps({"status": job["status"], "last_error": job["last_error"],
                          "session_id": job["session_id"]}), file=sys.stderr)
        raise ControlError("worker_not_complete", "The job did not produce a verified pull request")
    if job["tests"] != json.dumps(command):
        raise ControlError("verification_mismatch", "The published job was verified with a different test command")
    if github.find_pull_request(repository, job["branch"], job["head_sha"]) != job["pr_url"]:
        raise ControlError("pull_mismatch", "Could not confirm the recorded pull request on GitHub")
    if git.branch_sha(root, repository.default_branch, configured=False) != before:
        raise ControlError("default_branch_moved", "The default branch moved during the live check. Review remote history.")
    return {"pull_request": job["pr_url"], "session_id": job["session_id"], "head_sha": job["head_sha"],
            "default_branch": repository.default_branch, "default_branch_sha": before,
            "verified_test_argv": command, "single_worker_verified": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--demo", action="store_true", help="Authorize creating or reusing the fixed demo issue")
    parser.add_argument("--issue", help="An existing issue approved for this run")
    parser.add_argument("--allow-path", action="append", default=[])
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.demo == bool(args.issue):
        parser.error("Choose exactly one of --demo or --issue NUMBER")
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    os.umask(0o077)
    try:
        result = smoke(args.root, args.repo, "--create-demo" if args.demo else args.issue, args.allow_path, command)
    except (ControlError, OSError) as exc:
        print(f"Phase 3 smoke: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
