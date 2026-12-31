"""Run managed turns with the unmodified, user-authenticated Claude Code CLI."""

import json
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .base import RuntimeStatus
from .codex import ProcessRuntime, RuntimeEvent, RuntimeFailure, Sandbox, TurnEvents, TurnResult, session_id

REQUIRED_FLAGS = (
    "--restricted", "--permission-prompts", "--permission-mode", "--strict-mcp-config", "--mcp-config",
    "--print", "--output-format", "--verbose", "--tools", "--resume", "--json-schema",
)


@dataclass(frozen=True, slots=True)
class ClaudeStatus(RuntimeStatus):
    version: str | None = None
    auth: str = "unverified"
    failure: str | None = None


class ClaudeTurnEvents(TurnEvents):
    def handle(self, event: dict) -> None:
        kind = event["type"]
        if kind == "system" and event.get("subtype") == "init":
            super().handle({"type": "thread.started", "thread_id": event.get("session_id")})
        elif kind == "result":
            if self.session is None or session_id(event.get("session_id")) != self.session:
                raise RuntimeFailure("session_mismatch", "Claude Code returned a different session")
            if event.get("is_error") is not False or event.get("subtype") != "success":
                self.set_terminal("turn.failed")
                messages = event.get("errors")
                if not isinstance(messages, list):
                    messages = []
                self.error = " ".join(str(value) for value in [event.get("subtype"), event.get("result"), *messages])
                return
            self.set_terminal("turn.completed")
            if isinstance(event.get("structured_output"), dict):
                self.message = json.dumps(event["structured_output"])
            elif isinstance(event.get("result"), str):
                self.message = event["result"]
            usage = event.get("usage")
            if isinstance(usage, dict):
                keys = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
                self.usage = {key: usage[key] for key in keys if type(usage.get(key)) is int and usage[key] >= 0}

    def finish(self, exit_code: int, stderr: bytes, schema_enforced: bool) -> TurnResult:
        if self.terminal == "turn.failed" or exit_code:
            text = self.error + " " + stderr.decode("utf-8", errors="replace")
            if re.search(r"hit your limit|rate_limit|error_max_budget_usd", text, re.I):
                raise RuntimeFailure("limit_reached", "Claude Code reached a usage limit")
            if re.search(r"(not logged in|please run /login|authentication_error)", text, re.I):
                raise RuntimeFailure("auth_required", "Claude Code authentication is required")
        return super().finish(exit_code, stderr, schema_enforced)


class ClaudeRuntime(ProcessRuntime):
    def __init__(self, executable: str = "claude", *, timeout: float = 120):
        super().__init__(executable, timeout=timeout)
        self._supported: bool | None = None

    def diagnostic(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.executable, *arguments], env=self.environment(), stdin=subprocess.DEVNULL,
            capture_output=True, text=True, errors="replace", timeout=10, check=False,
        )

    def check_available(self) -> ClaudeStatus:
        try:
            version_check = self.diagnostic("--version")
            version = re.search(r"\b(\d+\.\d+\.\d+)\s+\(Claude Code\)", version_check.stdout)
            if version_check.returncode or not version:
                return ClaudeStatus("claude", False, failure="version_unavailable")
            result = self.diagnostic("auth", "status")
            if result.returncode or json.loads(result.stdout).get("loggedIn") is not True:
                return ClaudeStatus("claude", False, version[1], failure="auth_required")
            if not self.supports_managed_turns():
                return ClaudeStatus("claude", False, version[1], failure="unsupported_cli")
        except FileNotFoundError:
            return ClaudeStatus("claude", False, failure="cli_missing")
        except subprocess.TimeoutExpired:
            return ClaudeStatus("claude", False, failure="timeout")
        except (OSError, ValueError, AttributeError, RecursionError):
            return ClaudeStatus("claude", False, failure="cli_unavailable")
        return ClaudeStatus("claude", True, version[1], "official_cli")

    def supports_managed_turns(self) -> bool:
        if self._supported is None:
            result = self.diagnostic("--help")
            self._supported = result.returncode == 0 and all(flag in result.stdout for flag in REQUIRED_FLAGS)
        return self._supported

    def event_stream(self, run_id: str, identifier: str | None, emit: Callable[[RuntimeEvent], None]) -> TurnEvents:
        return ClaudeTurnEvents(run_id, identifier, emit)

    def command(self, sandbox: Sandbox, schema: Path | None, identifier: str | None,
                *, ephemeral: bool = False) -> tuple[list[str], bool]:
        if ephemeral or sandbox not in ("read-only", "workspace-write"):
            raise ValueError("Unsupported Claude Code turn mode")
        writing = sandbox == "workspace-write"
        command = [
            self.executable, "--print", "--output-format", "stream-json", "--verbose",
            "--restricted", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--permission-prompts", "none", "--permission-mode", "acceptEdits" if writing else "dontAsk",
            "--tools", "Read,Glob,Grep,Edit,Write" if writing else "",
        ]
        if schema is not None:
            command.extend(("--json-schema", schema.read_text(encoding="utf-8")))
        if identifier is not None:
            command.extend(("--resume", identifier))
        return command, schema is not None
