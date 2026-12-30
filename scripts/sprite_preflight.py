#!/usr/bin/env python3
"""Inspect the current Sprite using its configured CLI and connector access."""

import argparse
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4


REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
MATCHES = {"connected", "restricted", "available", "none"}
GIT_TRANSPORTS = ("https", "https-gh", "ssh")
TELNYX_APPLICATION_LIST = "/v2/call_control_applications?page%5Bsize%5D=1"


def run(*args: str, git: bool = False, include_stderr: bool = False) -> tuple[int, str]:
    env = os.environ.copy()
    if git:
        env["GIT_TERMINAL_PROMPT"] = "0"
        env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10")
    else:
        env.pop("OPENAI_API_KEY", None)
        env.pop("CODEX_API_KEY", None)
    try:
        result = subprocess.run(
            args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if include_stderr else subprocess.DEVNULL,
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


def saved_codex_login() -> tuple[str, int]:
    code, output = run("codex", "login", "status", include_stderr=True)
    if code == 0:
        if re.search(r"\blogged in using chatgpt\b", output, re.IGNORECASE):
            return "chatgpt", code
        return "other_login_method", code
    if re.search(r"\bnot logged in\b", output, re.IGNORECASE):
        return "signed_out", code
    return "unverified", code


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


def git_failure(code: int, output: str) -> str:
    if code == 124:
        return "timeout"
    if code == 127:
        return "git_missing"
    message = output.lower()
    failures = (
        ("ssh_host_verification_failed", ("host key verification failed", "host identification has changed")),
        ("tls_verification_failed", ("certificate verify failed", "certificate problem", "certificate verification failed")),
        ("network_error", (
            "could not resolve", "failed to connect", "connection timed out", "network is unreachable",
            "connection refused",
        )),
        ("repository_not_found_or_inaccessible", ("repository not found", "does not appear to be a git repository")),
        ("credentials_unavailable_or_rejected", (
            "could not read username", "could not read password", "authentication failed", "permission denied (publickey",
            "invalid username or token", "gh auth login",
        )),
        ("access_denied", ("write access to repository not granted", "returned error: 403")),
    )
    for reason, markers in failures:
        if any(marker in message for marker in markers):
            return reason
    return "git_command_failed"


def check_git_transport(repository: str, transport: str) -> dict[str, object]:
    attempt: dict[str, object] = {"transport": transport, "checkout": False, "push_dry_run": False}
    settings = ("-c", "core.hooksPath=/dev/null")
    url = f"https://github.com/{repository}.git"
    if transport == "ssh":
        url = f"git@github.com:{repository}.git"
    if transport == "https-gh":
        if not shutil.which("gh"):
            return {**attempt, "failure": "github_cli_missing"}
        settings += ("-c", "credential.helper=", "-c", "credential.https://github.com.helper=!gh auth git-credential")

    with tempfile.TemporaryDirectory(prefix="personal-agent-preflight-") as root:
        checkout = str(Path(root) / "checkout")
        code, output = run("git", *settings, "clone", "--depth", "1", url, checkout, git=True, include_stderr=True)
        if code != 0:
            return {**attempt, "stage": "clone", "exit_code": code, "failure": git_failure(code, output)}
        code, _ = run("git", "-C", checkout, "rev-parse", "--verify", "HEAD", git=True)
        if code != 0:
            return {**attempt, "stage": "checkout_head", "exit_code": code, "failure": "head_unavailable"}
        attempt["checkout"] = True
        branch = f"refs/heads/personal-agent-preflight-{uuid4().hex}"
        code, output = run(
            "git", *settings, "-C", checkout, "push", "--dry-run", "--no-verify", "origin", f"HEAD:{branch}",
            git=True, include_stderr=True,
        )
        if code != 0:
            return {**attempt, "stage": "push_dry_run", "exit_code": code, "failure": git_failure(code, output)}
        return {**attempt, "push_dry_run": True}


def git_probe(repository: str, transport: str) -> dict[str, object]:
    attempts = []
    for method in GIT_TRANSPORTS if transport == "auto" else (transport,):
        attempt = check_git_transport(repository, method)
        attempts.append(attempt)
        if attempt["push_dry_run"]:
            break
    return {
        "checkout": any(attempt["checkout"] for attempt in attempts),
        "push_dry_run": any(attempt["push_dry_run"] for attempt in attempts),
        "attempts": attempts,
    }


def deepgram_request(gateway_path: str, route: str, body: bytes, content_type: str, limit: int) -> tuple[int, str, bytes]:
    connection = http.client.HTTPConnection("sprite.internal", timeout=15)
    try:
        connection.request("POST", gateway_path + route, body, {"Content-Type": content_type})
        response = connection.getresponse()
        media_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
        return response.status, media_type, response.read(limit + 1) if response.status == 200 else b""
    finally:
        connection.close()


def deepgram_smoke() -> dict[str, object]:
    report = {"deepgram_round_trip": False, "encoding": "mulaw", "sample_rate_hz": 8000}
    code, output = run("sprite-env", "connectors", "find", "deepgram")
    try:
        discovery = json.loads(output) if code == 0 else None
    except ValueError:
        discovery = None
    gateway = gateway_url(discovery, "deepgram")
    if gateway is None:
        return {**report, "failure": "deepgram_gateway_unavailable"}
    prefix = urlsplit(gateway).path
    sample = "The verification word is blue."
    max_audio_bytes = 8000 * 5
    try:
        started = time.monotonic()
        status, media_type, audio = deepgram_request(
            prefix, "/v1/speak?model=aura-2-thalia-en&encoding=mulaw&sample_rate=8000&container=none",
            json.dumps({"text": sample}).encode("utf-8"), "application/json", max_audio_bytes,
        )
        report.update(tts_http_status=status, tts_ms=round((time.monotonic() - started) * 1000))
        if status != 200:
            return {**report, "failure": "synthesis_rejected"}
        if media_type != "audio/mulaw" or not 0 < len(audio) <= max_audio_bytes:
            return {**report, "failure": "unexpected_synthesized_audio"}

        started = time.monotonic()
        max_result_bytes = 65536
        status, media_type, result = deepgram_request(
            prefix, "/v1/listen?model=nova-3&encoding=mulaw&sample_rate=8000&channels=1",
            audio, "audio/mulaw", max_result_bytes,
        )
        report.update(stt_http_status=status, stt_ms=round((time.monotonic() - started) * 1000),
                      audio_seconds=round(len(audio) / 8000, 3))
        if status != 200:
            return {**report, "failure": "transcription_rejected"}
        if media_type != "application/json" or len(result) > max_result_bytes:
            return {**report, "failure": "unexpected_transcription_response"}
    except (OSError, http.client.HTTPException):
        return {**report, "failure": "deepgram_transport_error"}

    try:
        transcript = json.loads(result)["results"]["channels"][0]["alternatives"][0]["transcript"]
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        return {**report, "failure": "unexpected_transcription_response"}
    if not isinstance(transcript, str) or re.findall(r"[a-z]+", transcript.lower()) != re.findall(r"[a-z]+", sample.lower()):
        return {**report, "failure": "transcript_did_not_match"}
    return {**report, "deepgram_round_trip": True}


def voice_preflight() -> int:
    telnyx = connector_probe("telnyx", TELNYX_APPLICATION_LIST)
    deepgram = connector_probe("deepgram", None)
    ready = all(connector.get("internal_http_gateway") is True for connector in (telnyx, deepgram))
    print(json.dumps({
        "voice_connectors_discovered": ready,
        "telnyx_connector": telnyx,
        "deepgram_connector": deepgram,
        "telnyx_write_operations": "unverified",
        "voice_round_trip": "unverified",
    }, indent=2))
    return 0 if ready else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", metavar="OWNER/REPO", help="Explicitly authorized, non-empty disposable GitHub repository")
    parser.add_argument("--git-transport", choices=(*GIT_TRANSPORTS, "auto"), default="https")
    voice = parser.add_mutually_exclusive_group()
    voice.add_argument("--voice-only", action="store_true", help="Check voice connectors without dialing or processing audio")
    voice.add_argument("--deepgram-smoke", action="store_true", help="Synthesize and transcribe one fixed test phrase using Deepgram quota")
    args = parser.parse_args()
    if args.repo and (args.voice_only or args.deepgram_smoke):
        parser.error("Voice diagnostics do not use a GitHub repository")
    if args.voice_only:
        return voice_preflight()
    if args.deepgram_smoke:
        report = deepgram_smoke()
        print(json.dumps(report, indent=2))
        return 0 if report["deepgram_round_trip"] else 1
    if args.repo and (not REPOSITORY.fullmatch(args.repo) or args.repo.rsplit("/", 1)[1] in {".", ".."}):
        parser.error("--repo must be a GitHub OWNER/REPO")

    github = connector_probe("github", f"/repos/{args.repo}" if args.repo else None)
    telnyx = connector_probe("telnyx", TELNYX_APPLICATION_LIST)
    git_access = git_probe(args.repo, args.git_transport) if args.repo else None
    codex_login, codex_status_code = saved_codex_login()
    report = {
        "python_version": ".".join(map(str, sys.version_info[:3])),
        "git_version": version("git", "--version"),
        "codex_version": version("codex", "--version"),
        "codex_saved_login": codex_login,
        "codex_login_status_exit_code": codex_status_code,
        "github_connector": github,
        "telnyx_connector": telnyx,
        "git_repository_access": git_access,
        "telnyx_write_operations": "unverified",
    }
    print(json.dumps(report, indent=2))
    ready = (
        sys.version_info >= (3, 11) and report["git_version"] and report["codex_version"]
        and report["codex_saved_login"] == "chatgpt"
        and github.get("repository_identity_verified") and telnyx.get("internal_http_gateway")
        and git_access and git_access["push_dry_run"]
    )
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
