"""Plan and inspect the platform's sleeping-Sprite recheck."""

import argparse
import json
import os
import re
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .commands import run_command
from .models import ControlError


NAME = "personal-agent-recheck"
TIMEOUT_SECONDS = 60
MAX_AUTOMATIONS = 10


def add_recheck_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--timezone", required=True, help="IANA timezone from the Sprite's contact profile")
    parser.add_argument("--cron", default="*/15 * * * *")
    parser.add_argument("--agent-bin", type=Path, required=True, help="Absolute CLI path inside the Sprite")
    parser.add_argument("--agent-config", type=Path, required=True, help="Absolute config path inside the Sprite")


@dataclass(frozen=True, slots=True)
class Recheck:
    org: str
    sprite: str
    timezone: str
    cron: str
    agent_bin: Path
    agent_config: Path

    @classmethod
    def from_args(cls, org: str, sprite: str, args: argparse.Namespace) -> "Recheck":
        if not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name) for name in (org, sprite)):
            raise ControlError("invalid_sprite_target", "Supply the Fly organization slug and Sprite name")
        try:
            ZoneInfo(args.timezone)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ControlError("invalid_timezone", "Supply the contact profile's IANA timezone") from exc
        if len(args.cron.split()) != 5:
            raise ControlError("invalid_cron", "Supply a five-field cron expression")
        if not args.agent_bin.is_absolute() or not args.agent_config.is_absolute():
            raise ControlError("invalid_agent_path", "Supply absolute Sprite paths for the agent and profile")
        return cls(org, sprite, args.timezone, " ".join(args.cron.split()), args.agent_bin, args.agent_config)

    @property
    def argv(self) -> list[str]:
        return [str(self.agent_bin), "--config", str(self.agent_config), "wake", "--wait"]

    def fly(self, operation: str) -> list[str]:
        executable = (os.environ.get("FLY_CLI") or shutil.which("fly") or shutil.which("flyctl")
                      or str(Path.home() / ".fly/bin/fly"))
        return [executable, "sprites", "automations", operation, "-o", self.org, "--json", self.sprite]

    def inspect(self) -> dict:
        result = run_command(self.fly("list"))
        if result.exit_code:
            raise ControlError("automation_read_failed", "Fly could not list automations. Check backend, login and scope.")
        try:
            items = json.loads(result.stdout)["automations"]
            if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
                raise ValueError("automation list")
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            raise ControlError("automation_read_failed", "Fly returned an invalid automation list") from exc
        found = next((item for item in items if item.get("name") == NAME), None)
        report = {"name": NAME, "count": len(items), "limit": MAX_AUTOMATIONS, "ready": False}
        if found is None:
            return {**report, "status": "missing"}
        when, action = found.get("when"), found.get("action")
        # Fly returns the IANA Etc/UTC alias as UTC in automation metadata.
        expected_zone = "UTC" if self.timezone == "Etc/UTC" else self.timezone
        schedule_matches = isinstance(when, dict) and all(
            when.get(key) == expected for key, expected in
            {"type": "cron", "expression": self.cron, "timezone": expected_zone}.items()
        )
        action_matches = (isinstance(action, dict) and action.get("type") == "exec"
                          and action.get("argv") == self.argv and action.get("after", "none") == "none"
                          and action.get("timeout") == TIMEOUT_SECONDS)
        status = "definition_mismatch"
        if schedule_matches and action_matches:
            status = "enabled" if found.get("enabled") is True else "paused"
        return {**report, "status": status, "ready": status == "enabled",
                "next_run_at": found.get("next_run_at"), "last_finished_at": found.get("last_finished_at"),
                "last_exit_code": found.get("last_exit_code"), "last_run_error": bool(found.get("last_error"))}

    def create_command(self, *, paused: bool) -> list[str]:
        pause_flag = ["--paused"] if paused else []
        return [*self.fly("create"), NAME, "--cron", self.cron, "--timezone", self.timezone,
                "--exec", "--after", "none", "--timeout", f"{TIMEOUT_SECONDS}s", *pause_flag, "--", *self.argv]

    def provision(self, *, paused: bool) -> dict:
        report = self.inspect()
        if report["status"] == "missing":
            if report["count"] >= MAX_AUTOMATIONS:
                raise ControlError("automation_limit", "The Sprite already has ten automations")
            result = run_command(self.create_command(paused=paused))
            if result.exit_code:
                raise ControlError("automation_create_failed", "Fly refused the automation. Check access and schedule.")
            report = self.inspect()
        if report["status"] != ("paused" if paused else "enabled"):
            raise ControlError("automation_needs_review", "Inspect the existing named automation in Fly before changing it")
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision the Sprites 2 sleeping-Sprite recheck")
    parser.add_argument("org")
    parser.add_argument("sprite")
    add_recheck_arguments(parser)
    parser.add_argument("--apply", action="store_true", help="Create the schedule in Fly")
    parser.add_argument("--paused", action="store_true", help="Create the schedule paused for inspection")
    args = parser.parse_args()
    try:
        recheck = Recheck.from_args(args.org, args.sprite, args)
        if args.apply:
            print(json.dumps(recheck.provision(paused=args.paused), indent=2))
        else:
            print(shlex.join(recheck.create_command(paused=args.paused)))
    except ControlError as exc:
        parser.exit(1, f"{exc.code}: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
