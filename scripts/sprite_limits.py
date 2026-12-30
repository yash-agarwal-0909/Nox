#!/usr/bin/env python3
"""Preview optional Sprites 2 limits from the operator's machine."""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile
from decimal import Decimal
from pathlib import Path


EGRESS_NOTICE = """A Sprite cannot change its own egress policy (403 network_policy_read_only).
Enabling a policy disables suspend. An idle Sprite is warm-stopped instead,
which ends background processes. The first policy also cold-restarts the Sprite.
Wait for active jobs and calls to finish before applying.
Domain rules do not support IPv6, end-to-end certificate pinning or mTLS.
Import /.fly/run/egress/extra-ca.pem into custom trust stores."""

BASE_DOMAINS = ("sprite.internal", "github.com", "api.github.com", "chatgpt.com", "auth.openai.com")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    egress = actions.add_parser("egress", help="Preview a host egress policy for the HTTPS Git and Codex profile")
    egress.add_argument("--discord-direct", action="store_true", help="Include discord.com for explicit direct transport")
    egress.add_argument("--voice-callback-host", help="Exact HTTPS hostname already in the voice profile")
    spend = actions.add_parser("spend", help="Preview the monthly Fly spend limit in USD")
    spend_mode = spend.add_mutually_exclusive_group(required=True)
    spend_mode.add_argument("--usd")
    spend_mode.add_argument("--show", action="store_true")
    for action in (egress, spend):
        action.add_argument("org")
        action.add_argument("sprite")
        action.add_argument("--apply", action="store_true", help="Explicitly authorize applying the previewed setting")
    args = parser.parse_args()
    if not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name) for name in (args.org, args.sprite)):
        parser.error("Supply the Fly organization slug and Sprite name")
    fly = (os.environ.get("FLY_CLI") or shutil.which("fly") or shutil.which("flyctl")
           or str(Path.home() / ".fly/bin/fly"))
    target = ["-o", args.org, args.sprite]
    policy = None
    if args.action == "egress":
        print(EGRESS_NOTICE, file=sys.stderr)
        domains = list(BASE_DOMAINS)
        if args.discord_direct:
            domains.append("discord.com")
        if args.voice_callback_host:
            host = args.voice_callback_host.lower()
            if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*", host):
                parser.error("Supply an exact callback hostname without scheme, port, wildcard or path")
            domains.append(host)
        policy = json.dumps({"rules": [{"domain": name, "action": "allow"} for name in dict.fromkeys(domains)]}, indent=2)
        command = [fly, "sprites", "network-policy", "set", *target, "--file", "-"]
    elif args.show:
        if args.apply:
            parser.error("--show is read-only and cannot be combined with --apply")
        command = [fly, "sprites", "spend-limit", *target]
    else:
        if (not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", args.usd)
                or not Decimal("0.01") <= Decimal(args.usd) <= Decimal("1000000")):
            parser.error("Use a USD amount from 0.01 through 1000000 with at most two decimal places")
        command = [fly, "sprites", "spend-limit", "set", *target, args.usd]
    if args.apply or (args.action == "spend" and args.show):
        if Path("/.fly/AGENTS.md").is_file() or shutil.which("sprite-env"):
            parser.error("Run this helper from your Fly operator terminal outside the Sprite")
        try:
            if policy is None:
                return subprocess.run(command, check=False).returncode
            with NamedTemporaryFile(mode="w", prefix="personal-agent-egress-", suffix=".json") as file:
                file.write(policy)
                file.flush()
                return subprocess.run([*command[:-1], file.name], check=False).returncode
        except OSError as exc:
            parser.exit(1, f"Could not run Fly CLI: {exc.strerror}\n")
    print(shlex.join(command))
    if policy is not None:
        print(policy)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
