#!/usr/bin/env python3
"""Prepare or run the NOX preview on a Sprite using private local credentials."""

import argparse
import os
import secrets
import shutil
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = Path.home() / ".local/state/nox-preview"


def private_dir():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = STATE.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise SystemExit("NOX preview state must be a private directory owned by the Sprite user.")


def private_value(name, default=None):
    path = STATE / name
    if default is not None:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(default + "\n")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK),
                   encoding="utf-8") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise SystemExit(f"NOX preview {name} must be owner-only.")
        return file.read(256).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "web", "demo"))
    parser.add_argument("--repo")
    parser.add_argument("--issue", type=int)
    args = parser.parse_args()
    os.umask(0o077)
    private_dir()
    if args.action == "prepare":
        private_value("token", secrets.token_hex(32))
        private_value("access-code", secrets.token_urlsafe(24))
        private_value("demo.toml", 'git_transport = "https-gh"')
        return

    environment = os.environ.copy()
    environment["PERSONAL_AGENT_DEMO_TOKEN"] = private_value("token")
    if args.action == "web":
        environment["PERSONAL_AGENT_DEMO_ACCESS_CODE"] = private_value("access-code")
        environment["PERSONAL_AGENT_DEMO_URL"] = "http://127.0.0.1:8767"
        node = shutil.which("node")
        if not node:
            raise SystemExit("Node.js is required to start the NOX website.")
        os.chdir(ROOT / "web_final")
        os.execve(node, [node, "node_modules/next/dist/bin/next", "start",
                         "--hostname", "0.0.0.0", "--port", "3000"], environment)

    if not args.repo:
        parser.error("The demo service requires --repo OWNER/REPO.")
    environment["PYTHONPATH"] = str(ROOT / "src")
    argv = [sys.executable, "-B", "-m", "personal_agent.demo", "--config", str(STATE / "demo.toml"),
            "--repo", args.repo, "--state", str(STATE / "runs")]
    if args.issue is not None:
        argv.extend(("--issue", str(args.issue)))
    os.execve(sys.executable, argv, environment)


if __name__ == "__main__":
    main()
