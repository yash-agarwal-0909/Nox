import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

from .api import request
from .checkpoints import create_checkpoint, inspect_checkpoints
from .config import Config, ConfigError, default_config_path
from .contact_policy import CONTACT_MODES
from .db import Store
from .discord_clarification import discord_command
from .models import ControlError, IDENTIFIER
from .retention import clean_worktree, delete_voice_receipt
from .setup import configure, doctor
from .sprite_automation import Recheck, add_recheck_arguments
from .voice_clarification import VoiceReceipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Control the local personal agent service")
    parser.add_argument("--config", type=Path, default=default_config_path())
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health")
    commands.add_parser("list")
    wake_command = commands.add_parser("wake")
    wake_command.add_argument("--after-runtime-recovery", action="store_true",
                              help="Release an automatic dispatch hold after fixing authentication or usage limits")
    wake_command.add_argument("--wait", action="store_true", help="Wait up to 30 seconds for the control service")
    configure_command = commands.add_parser("setup")
    configure_command.add_argument("--runtime", choices=("codex", "claude"), default="codex")
    configure_command.add_argument("--automatic", action="store_true")
    configure_command.add_argument("--sprite-lease", action="store_true")
    doctor_command = commands.add_parser("doctor")
    doctor_command.add_argument("--connectors", action="store_true")
    doctor_command.add_argument("--repo", help="Check GitHub API and native Git read access to OWNER/REPO")
    doctor_checks = doctor_command.add_subparsers(dest="doctor_check")
    automation = doctor_checks.add_parser("automation", help="Inspect the scheduled recheck from a Fly operator terminal")
    automation.add_argument("org")
    automation.add_argument("sprite")
    add_recheck_arguments(automation)
    checkpoint = commands.add_parser("checkpoint", help="Create or inspect a Sprite checkpoint in the Sprite shell")
    checkpoint_actions = checkpoint.add_subparsers(dest="checkpoint_action", required=True)
    create = checkpoint_actions.add_parser("create")
    create.add_argument("--comment", required=True)
    create.add_argument("--confirm", required=True, action="store_true")
    checkpoint_actions.add_parser("list")
    diff = checkpoint_actions.add_parser("diff")
    diff.add_argument("checkpoint_id")
    diff.add_argument("path", type=Path)
    delegate = commands.add_parser("delegate")
    delegate.add_argument("--repo", required=True)
    delegate.add_argument("--issue", type=int, action="append", required=True)
    delegate.add_argument("--idempotency-key", required=True)
    delegate.add_argument("--constraints", default="")
    delegate.add_argument("--contact", choices=CONTACT_MODES, help="Explicitly approve automatic blocker delivery")
    policies = delegate.add_mutually_exclusive_group()
    policies.add_argument("--policy", type=Path)
    policies.add_argument("--policy-json")
    status = commands.add_parser("status")
    status.add_argument("delegation_id")
    report = commands.add_parser("report")
    report.add_argument("delegation_id")
    for action in ("pause", "resume", "cancel", "prioritize"):
        control = commands.add_parser(action)
        control.add_argument("job_id")
        control.add_argument("--reason", required=True)
        control.add_argument("--confirm", required=True, action="store_true")
        if action == "prioritize":
            control.add_argument("--priority", required=True, type=int)
    decisions = commands.add_parser("decisions")
    decisions.add_argument("--repo", required=True)
    for action in ("remember", "forget"):
        decision = commands.add_parser(action)
        decision.add_argument("--repo", required=True)
        decision.add_argument("name")
        if action == "remember":
            decision.add_argument("value")
        decision.add_argument("--confirm", required=True, action="store_true")
    snooze = commands.add_parser("contact-snooze")
    snooze.add_argument("channel", choices=("discord", "voice"))
    limit = snooze.add_mutually_exclusive_group(required=True)
    limit.add_argument("--until")
    limit.add_argument("--clear", action="store_true")
    snooze.add_argument("--confirm", required=True, action="store_true")
    for action in ("worktree-clean", "voice-forget"):
        cleanup = commands.add_parser(action)
        cleanup.add_argument("identifier")
        cleanup.add_argument("--confirm", required=True, action="store_true")
    clarification = commands.add_parser("clarification")
    clarification.add_argument("clarification_id")
    answer = commands.add_parser("answer")
    answer.add_argument("--clarification", required=True)
    answer.add_argument("--job", required=True)
    answer.add_argument("--session", required=True)
    answer.add_argument("--choice", required=True)
    answer.add_argument("--confirm", required=True, action="store_true")
    voice_confirm = commands.add_parser("voice-confirm")
    voice_confirm.add_argument("--receipt", type=Path, help="Receipt file for a manual call")
    voice_confirm.add_argument("--clarification", required=True)
    voice_confirm.add_argument("--choice", required=True)
    voice_confirm.add_argument("--confirm", required=True, action="store_true")
    voice_review = commands.add_parser("voice-review")
    voice_review.add_argument("--clarification", required=True)
    discord_send = commands.add_parser("discord-send")
    discord_send.add_argument("clarification_id")
    discord_send.add_argument("--send", required=True, action="store_true")
    discord_receive = commands.add_parser("discord-receive")
    discord_receive.add_argument("clarification_id")
    args = parser.parse_args(argv)

    payload = {"op": args.command}
    if args.command == "delegate":
        payload.update(
            repository=args.repo, issues=args.issue, constraints=args.constraints,
            idempotency_key=args.idempotency_key,
        )
        if args.contact:
            payload["contact"] = args.contact
    if args.command == "status":
        payload["delegation_id"] = args.delegation_id
    if args.command in {"pause", "resume", "cancel", "prioritize"}:
        payload = dict(op="job-control", action=args.command, job_id=args.job_id, reason=args.reason,
                       priority=getattr(args, "priority", None), confirmed=args.confirm)
    if args.command in {"remember", "forget"}:
        payload = dict(op="decision", repository=args.repo, name=args.name, decision=getattr(args, "value", None),
                       confirmed=args.confirm)
    if args.command == "decisions":
        payload["repository"] = args.repo
    if args.command == "contact-snooze":
        payload.update(channel=args.channel, until=args.until, confirmed=args.confirm)
    if args.command == "clarification":
        payload["clarification_id"] = args.clarification_id
    if args.command == "answer":
        payload.update(clarification_id=args.clarification, job_id=args.job, session_id=args.session,
                       choice=args.choice, confirmed=args.confirm)
    if args.command == "wake" and args.after_runtime_recovery:
        payload["after_runtime_recovery"] = True

    try:
        if args.command == "doctor" and args.doctor_check == "automation":
            result = Recheck.from_args(args.org, args.sprite, args).inspect()
            print(json.dumps(result, indent=2))
            return 0 if result["ready"] else 1
        if args.command == "checkpoint":
            if args.checkpoint_action == "create":
                create_checkpoint(Config.load(args.config), args.comment)
                return 0
            return inspect_checkpoints(args)
        if args.command == "setup":
            configure(args.config, automatic=args.automatic, sprite_lease=args.sprite_lease, runtime=args.runtime)
            print(json.dumps({"config": str(args.config), "automatic": args.automatic}, indent=2))
            return 0
        config = Config.load(args.config)
        if args.command in {"report", "worktree-clean", "voice-forget"}:
            store = Store(config.state_dir / "state.sqlite3")
            if args.command == "report":
                if not IDENTIFIER.fullmatch(args.delegation_id):
                    raise ControlError("invalid_request", "Invalid delegation ID")
                result = store.report(args.delegation_id)
            else:
                clean = clean_worktree if args.command == "worktree-clean" else delete_voice_receipt
                result = clean(config, store, args.identifier)
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"discord-send", "discord-receive"}:
            result = discord_command(config, args.config.with_name("discord.toml"), args.clarification_id,
                                     sending=args.command == "discord-send")
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"voice-review", "voice-confirm"}:
            if not IDENTIFIER.fullmatch(args.clarification):
                raise ControlError("invalid_clarification", "Expected a valid clarification ID")
            path = config.state_dir / "contact-voice" / args.clarification / "answer.json"
            receipt = VoiceReceipt.load(getattr(args, "receipt", None) or path)
            if args.command == "voice-review":
                if receipt.clarification_id != args.clarification:
                    raise ControlError("clarification_scope_mismatch", "Voice receipt belongs to a different clarification")
                result = {"clarification_id": receipt.clarification_id, "recognized_choice": receipt.choice}
            else:
                result = receipt.confirm(config.socket_path, args.clarification, args.choice)
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "delegate" and (args.policy is not None or args.policy_json is not None):
            try:
                payload["policy"] = json.loads(args.policy.read_text(encoding="utf-8") if args.policy else args.policy_json)
            except (OSError, ValueError, RecursionError) as exc:
                raise ControlError("invalid_policy", "Could not read the approved execution policy JSON") from exc
        if args.command == "wake" and args.wait:
            deadline = time.monotonic() + 30
            while True:
                try:
                    result = request(config.socket_path, payload, timeout=2)
                    break
                except ControlError as exc:
                    if exc.code != "service_unavailable" or time.monotonic() >= deadline:
                        raise
                    time.sleep(1)
        else:
            if args.command == "doctor":
                result = doctor(config, connectors=args.connectors, repository=args.repo)
            else:
                result = request(config.socket_path, payload)
    except ConfigError as exc:
        print(f"config_error: {exc}", file=sys.stderr)
        return 1
    except ControlError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error):
        print("state_unavailable: Could not access local agent state", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 1 if args.command in {"health", "doctor"} and not result["ready"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
