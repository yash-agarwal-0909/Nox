#!/usr/bin/env python3
"""Inspect the current Sprite using its configured CLI and connector access."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4


REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
MATCHES = {"connected", "restricted", "available", "none"}


def run(*args: str, git: bool = False, status_on_stderr: bool = False) -> tuple[int, str]:
    env = os.environ.copy()
    if git:
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes"
    else:
        env.pop("OPENAI_API_KEY", None)
        env.pop("CODEX_API_KEY", None)
    try:
        result = subprocess.run(
            args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if status_on_stderr else subprocess.DEVNULL,
            text=True, errors="replace", timeout=25,
        )
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        return 124, ""
    return result.returncode, result.stdout


def version(*args: str) -> str | None:
    code, output = run(*args)
    match = re.search(r"\b\d+\.\d+\.\d+\b", output)
    return match[0] if code == 0 and match else None


def saved_codex_login() -> str:
    code, output = run("codex", "login", "status", status_on_stderr=True)
    if code != 0:
        return "unverified"
    if re.search(r"\blogged in using chatgpt\b", output, re.IGNORECASE):
        return "chatgpt"
    return "other_login_method"


def gateway_url(payload: object, provider: str) -> str | None:
    if not isinstance(payload, dict) or payload.get("match") != "connected":
        return None
    connector = payload.get("connector")
    if not isinstance(connector, dict):
        return None
    url = connector.get("gateway_base_url")
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme != "http" or parsed.netloc != "sprite.internal" or parsed.query or parsed.fragment:
        return None
    if not re.fullmatch(rf"/v1/gateway/{provider}/[A-Za-z0-9_-]+/?", parsed.path):
        return None
    return url.rstrip("/")


def connector_probe(provider: str, route: str | None) -> dict[str, object]:
    code, output = run("sprite-env", "connectors", "find", provider)
    if code != 0:
        return {"match": "unverified", "exit_code": code}
    try:
        payload = json.loads(output)
    except ValueError:
        return {"match": "invalid_discovery"}
    match = payload.get("match") if isinstance(payload, dict) else None
    if not isinstance(match, str) or match not in MATCHES:
        return {"match": "invalid_discovery"}
    result: dict[str, object] = {"match": match}
    if match != "connected":
        return result

    gateway = gateway_url(payload, provider)
    result["internal_http_gateway"] = gateway is not None
    if provider == "telnyx":
        snippet = payload["connector"].get("usage_snippet", "") if gateway else ""
        result["examples_mention"] = [
            operation for operation in ("/calls", "playback_start", "streaming_start", "record_start")
            if isinstance(snippet, str) and operation in snippet
        ]
    if gateway and route:
        code, output = run(
            "curl", "-q", "--silent", "--max-time", "15", "--noproxy", "*",
            "--max-filesize", "262144", "--write-out", "\n%{http_code}", gateway + route,
        )
        body, _, status = output.rpartition("\n")
        result["read_http_status"] = int(status) if code == 0 and re.fullmatch(r"[1-5]\d\d", status) else None
        if provider == "github" and result["read_http_status"] == 200:
            try:
                resource = json.loads(body)
            except ValueError:
                resource = None
            full_name = resource.get("full_name") if isinstance(resource, dict) else None
            result["repository_identity_verified"] = (
                isinstance(full_name, str) and full_name.lower() == route.removeprefix("/repos/").lower()
            )
    return result


def git_probe(repository: str, transport: str) -> dict[str, bool]:
    url = (
        f"https://github.com/{repository}.git" if transport == "https"
        else f"git@github.com:{repository}.git"
    )
    with tempfile.TemporaryDirectory(prefix="personal-agent-preflight-") as root:
        checkout = str(Path(root) / "checkout")
        code, _ = run("git", "-c", "core.hooksPath=/dev/null", "clone", "--depth", "1", url, checkout, git=True)
        if code == 0:
            code, _ = run("git", "-C", checkout, "rev-parse", "--verify", "HEAD", git=True)
        if code != 0:
            return {"checkout": False, "push_dry_run": False}
        branch = f"refs/heads/personal-agent-preflight-{uuid4().hex}"
        code, _ = run("git", "-C", checkout, "push", "--dry-run", "--no-verify", "origin", f"HEAD:{branch}", git=True)
        return {"checkout": True, "push_dry_run": code == 0}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", metavar="OWNER/REPO", help="Explicitly authorized, non-empty disposable GitHub repository")
    parser.add_argument("--git-transport", choices=("https", "ssh"), default="https")
    args = parser.parse_args()
    if args.repo and (not REPOSITORY.fullmatch(args.repo) or args.repo.rsplit("/", 1)[1] in {".", ".."}):
        parser.error("--repo must be a GitHub OWNER/REPO")

    github = connector_probe("github", f"/repos/{args.repo}" if args.repo else None)
    telnyx = connector_probe("telnyx", "/v2/call_control_applications?page%5Bsize%5D=1")
    git_access = git_probe(args.repo, args.git_transport) if args.repo else None
    report = {
        "python_version": ".".join(map(str, sys.version_info[:3])),
        "git_version": version("git", "--version"),
        "codex_version": version("codex", "--version"),
        "codex_saved_login": saved_codex_login(),
        "github_connector": github,
        "telnyx_connector": telnyx,
        "git_repository_access": git_access,
        "telnyx_write_operations": "unverified",
    }
    print(json.dumps(report, indent=2))
    ready = (
        sys.version_info >= (3, 11) and report["git_version"] and report["codex_version"]
        and report["codex_saved_login"] == "chatgpt"
        and github.get("repository_identity_verified") and telnyx.get("read_http_status") == 200
        and git_access and all(git_access.values())
    )
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
