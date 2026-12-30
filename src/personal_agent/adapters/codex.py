import json
import os
import re
import selectors
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock
from typing import Literal
from uuid import UUID, uuid4

from ..commands import worker_lock_fds
from .base import RuntimeStatus


MAX_LINE_BYTES = 256 * 1024
MAX_PROMPT_BYTES = 128 * 1024
STDERR_BYTES = 16 * 1024
AUTH_OVERRIDES = ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN")
USAGE_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")
Sandbox = Literal["read-only", "workspace-write"]
Role = Literal["manager", "worker", "voice classifier"]


@dataclass(frozen=True, slots=True)
class CodexStatus(RuntimeStatus):
    version: str | None = None
    auth: str = "unverified"
    failure: str | None = None


@dataclass(frozen=True, slots=True)
class RuntimeEvent:
    kind: Literal["run_started", "session_started"]
    run_id: str
    session_id: str | None = None


@dataclass(frozen=True, slots=True)
class TurnResult:
    run_id: str
    session_id: str
    message: str
    usage: dict[str, int]
    schema_enforced: bool


class RuntimeFailure(Exception):
    def __init__(self, kind: str, message: str, *, run_id: str | None = None, session_id: str | None = None):
        super().__init__(message)
        self.kind = kind
        self.run_id = run_id
        self.session_id = session_id


def codex_environment() -> dict[str, str]:
    env = os.environ.copy()
    for name in AUTH_OVERRIDES:
        env.pop(name, None)
    return env


def classify_error(message: str) -> str:
    text = message.lower()
    markers = {
        "auth_required": ("not logged in", "unauthorized", "invalid_api_key", "token_expired", "status 401", "status: 401"),
        "limit_reached": (
            "usage limit", "usage_limit_reached", "rate limit", "rate_limit", "too many requests",
            "status 429", "status: 429", "insufficient_quota",
        ),
        "tool_denied": ("approval required", "approval denied", "rejected by policy", "sandbox denied", "tool denied"),
        "timeout": ("timed out", "deadline exceeded"),
        "retryable_failure": ("stream disconnected", "connection reset", "503 service unavailable", "502 bad gateway", "server overloaded"),
    }
    return next((kind for kind, phrases in markers.items() if any(phrase in text for phrase in phrases)), "permanent_failure")


def session_id(value: object) -> str:
    try:
        if isinstance(value, str) and len(value) == 36:
            normalized = str(UUID(value))
            if normalized == value.lower():
                return normalized
    except ValueError:
        pass
    raise RuntimeFailure("invalid_output", "Codex session ID must be a UUID")


def parse_events(lines: Iterable[bytes]) -> Iterator[dict]:
    """Parse Codex JSONL without retaining or exposing an invalid line."""
    for line in lines:
        if len(line) > MAX_LINE_BYTES:
            raise RuntimeFailure("invalid_output", "Codex event exceeds the size limit")
        if not line.strip():
            continue
        try:
            body = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError) as exc:
            raise RuntimeFailure("invalid_output", "Codex emitted malformed JSONL") from exc
        if not isinstance(body, dict) or not isinstance(body.get("type"), str):
            raise RuntimeFailure("invalid_output", "Codex emitted an invalid event envelope")
        yield body


class TurnEvents:
    def __init__(self, run_id: str, expected_session: str | None, emit: Callable[[RuntimeEvent], None]):
        self.run_id = run_id
        self.expected_session = expected_session
        self.emit = emit
        self.session: str | None = None
        self.message: str | None = None
        self.usage: dict[str, int] = {}
        self.terminal: str | None = None
        self.error = ""

    def handle(self, event: dict) -> None:
        kind = event["type"]
        if kind == "thread.started":
            identifier = session_id(event.get("thread_id"))
            if identifier != (self.session or self.expected_session or identifier):
                raise RuntimeFailure("session_mismatch", "Codex reported a different session from the one requested")
            if self.session is None:
                self.session = identifier
                self.emit(RuntimeEvent("session_started", self.run_id, identifier))
        elif kind == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                self.message = item["text"]
        elif kind == "turn.completed":
            self.set_terminal(kind)
            usage = event.get("usage")
            if isinstance(usage, dict):
                self.usage = {name: usage[name] for name in USAGE_FIELDS if type(usage.get(name)) is int and usage[name] >= 0}
        elif kind == "turn.failed":
            self.set_terminal(kind)
            error = event.get("error")
            if isinstance(error, dict) and isinstance(error.get("message"), str):
                self.error = error["message"][-STDERR_BYTES:]
        elif kind == "error" and isinstance(event.get("message"), str):
            self.error = event["message"][-STDERR_BYTES:]

    def set_terminal(self, kind: str) -> None:
        if self.terminal is not None:
            raise RuntimeFailure("invalid_output", "Codex emitted more than one terminal turn event")
        self.terminal = kind

    def finish(self, exit_code: int, stderr: bytes, schema_enforced: bool) -> TurnResult:
        if exit_code or self.terminal == "turn.failed":
            kind = classify_error(self.error + "\n" + stderr.decode("utf-8", errors="replace"))
            raise RuntimeFailure(kind, "Codex did not complete the turn")
        if self.terminal != "turn.completed" or self.session is None or not self.message:
            raise RuntimeFailure("invalid_output", "Codex exited without a session, completed turn, and final message")
        return TurnResult(self.run_id, self.session, self.message, self.usage, schema_enforced)


class ProcessRuntime:
    """Manage a bounded CLI turn and its cancellation."""

    def __init__(self, executable: str, *, timeout: float = 120):
        if not 0 < timeout <= 3600:
            raise ValueError("Timeout must be between zero and one hour")
        self.executable = executable
        self.timeout = timeout
        self._active: dict[str, Event] = {}
        self._lock = Lock()

    def environment(self) -> dict[str, str]:
        return os.environ.copy()

    def check_available(self) -> RuntimeStatus:
        raise NotImplementedError

    def event_stream(self, run_id: str, identifier: str | None, emit: Callable[[RuntimeEvent], None]) -> TurnEvents:
        raise NotImplementedError

    def command(self, sandbox: Sandbox, schema: Path | None, identifier: str | None,
                *, ephemeral: bool = False) -> tuple[list[str], bool]:
        raise NotImplementedError

    def start(
        self, role: Role, job_context: str, cwd: Path, *, sandbox: Sandbox = "read-only",
        schema: Path | None = None, emit: Callable[[RuntimeEvent], None] = lambda event: None,
        ephemeral: bool = False,
    ) -> TurnResult:
        if role not in ("manager", "worker", "voice classifier"):
            raise ValueError("Unknown coding CLI role")
        return self.run_turn(f"Role: {role}\n\n{job_context}", cwd, sandbox, schema, emit, None, ephemeral=ephemeral)

    def resume(
        self, identifier: str, prompt: str, cwd: Path, *, sandbox: Sandbox = "read-only",
        schema: Path | None = None, emit: Callable[[RuntimeEvent], None] = lambda event: None,
    ) -> TurnResult:
        return self.run_turn(prompt, cwd, sandbox, schema, emit, session_id(identifier))

    def cancel(self, run_id: str) -> bool:
        with self._lock:
            active = self._active.get(run_id)
            if active is None:
                return False
            active.set()
            return True

    def cancel_active(self) -> None:
        with self._lock:
            for active in self._active.values():
                active.set()

    def run_turn(
        self, prompt: str, cwd: Path, sandbox: Sandbox, schema: Path | None,
        emit: Callable[[RuntimeEvent], None], identifier: str | None, *, ephemeral: bool = False,
    ) -> TurnResult:
        prompt_bytes = prompt.encode("utf-8")
        if not prompt.strip() or len(prompt_bytes) > MAX_PROMPT_BYTES:
            raise ValueError("Coding CLI prompt is empty or exceeds the size limit")
        status = self.check_available()
        if not status.available:
            raise RuntimeFailure(status.failure or "auth_required", "The configured coding CLI is unavailable or needs authentication")
        command, schema_enforced = self.command(sandbox, schema, identifier, ephemeral=ephemeral)
        run_id, canceled = uuid4().hex, Event()
        events = self.event_stream(run_id, identifier, emit)
        with self._lock:
            self._active[run_id] = canceled
        try:
            emit(RuntimeEvent("run_started", run_id))
            return collect_turn(command, cwd, prompt_bytes, events, canceled, self.timeout, schema_enforced, self.environment())
        except RuntimeFailure as exc:
            exc.run_id = run_id
            exc.session_id = events.session or identifier
            raise
        except OSError as exc:
            raise RuntimeFailure("cli_unavailable", "Could not run the coding CLI in the selected workspace",
                                 run_id=run_id, session_id=events.session or identifier) from exc
        finally:
            with self._lock:
                self._active.pop(run_id, None)


class CodexRuntime(ProcessRuntime):
    """Run the official authenticated Codex CLI."""

    def __init__(self, executable: str = "codex", *, timeout: float = 120):
        super().__init__(executable, timeout=timeout)
        self._help: dict[bool, str] = {}

    def environment(self) -> dict[str, str]:
        return codex_environment()

    def event_stream(self, run_id: str, identifier: str | None, emit: Callable[[RuntimeEvent], None]) -> TurnEvents:
        return TurnEvents(run_id, identifier, emit)

    def diagnostic(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.executable, *args], env=codex_environment(), stdin=subprocess.DEVNULL,
            capture_output=True, text=True, errors="replace", timeout=10, check=False,
        )

    def check_available(self) -> CodexStatus:
        try:
            version_check = self.diagnostic("--version")
            match = re.search(r"\bcodex-cli\s+([0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?)", version_check.stdout)
            if version_check.returncode != 0 or not match:
                return CodexStatus("codex", False, failure="version_unavailable")
            version = match[1]
            login = self.diagnostic("login", "status")
        except FileNotFoundError:
            return CodexStatus("codex", False, failure="cli_missing")
        except subprocess.TimeoutExpired:
            return CodexStatus("codex", False, failure="timeout")
        except OSError:
            return CodexStatus("codex", False, failure="cli_unavailable")

        if login.returncode == 0 and re.search(r"\blogged in using ChatGPT\b", login.stdout + login.stderr, re.I):
            return CodexStatus("codex", True, version, "chatgpt")
        return CodexStatus("codex", False, version, failure="auth_required")

    def command(self, sandbox: Sandbox, schema: Path | None, identifier: str | None,
                *, ephemeral: bool = False) -> tuple[list[str], bool]:
        if sandbox not in ("read-only", "workspace-write"):
            raise ValueError("Unsupported Codex sandbox")
        resume = identifier is not None
        subcommand = ["exec", "resume"] if resume else ["exec"]
        if resume not in self._help:
            try:
                help_result = self.diagnostic(*subcommand, "--help")
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RuntimeFailure("cli_unavailable", "Could not inspect the Codex CLI flags") from exc
            if help_result.returncode or "--json" not in help_result.stdout:
                raise RuntimeFailure("unsupported_cli", "Codex does not advertise JSONL for this operation")
            self._help[resume] = help_result.stdout

        help_text = self._help[resume]
        command = [
            self.executable, "--sandbox", sandbox, "--ask-for-approval", "never",
            *subcommand, "--json", "-c", 'model_provider="openai"',
            "-c", "sandbox_workspace_write.network_access=false",
            "-c", "features.multi_agent=false", "-c", "features.multi_agent_v2=false",
        ]
        if "--skip-git-repo-check" in help_text:
            command.append("--skip-git-repo-check")
        if ephemeral:
            if resume or "--ephemeral" not in help_text:
                raise RuntimeFailure("unsupported_cli", "Codex cannot start an ephemeral turn")
            command.extend(("--ephemeral", "-c", "features.shell_tool=false", "-c", "mcp_servers={}",
                            "-c", 'web_search="disabled"'))
            if "--ignore-user-config" in help_text:
                command.append("--ignore-user-config")
        schema_enforced = schema is not None and "--output-schema" in help_text
        if schema_enforced:
            command.extend(("--output-schema", str(schema.resolve(strict=True))))
        if identifier is not None:
            command.append(identifier)
        command.append("-")
        return command, schema_enforced


def collect_turn(
    command: list[str], cwd: Path, prompt: bytes, events: TurnEvents,
    canceled: Event, timeout: float, schema_enforced: bool, environment: dict[str, str],
) -> TurnResult:
    if canceled.is_set():
        raise RuntimeFailure("canceled", "Coding CLI turn canceled")
    deadline = time.monotonic() + timeout
    with tempfile.TemporaryFile() as input_file:
        input_file.write(prompt)
        input_file.seek(0)
        process = subprocess.Popen(
            command, cwd=cwd, env=environment, stdin=input_file,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, pass_fds=worker_lock_fds(),
        )
        try:
            stderr = read_process(process, events, canceled, deadline)
            return events.finish(process.returncode, stderr, schema_enforced)
        except BaseException:
            stop_process_group(process)
            raise
        finally:
            if process.stdout is not None:
                process.stdout.close()
            if process.stderr is not None:
                process.stderr.close()


def read_process(process: subprocess.Popen, events: TurnEvents, canceled: Event, deadline: float) -> bytes:
    pending = b""
    stderr = b""
    assert process.stdout is not None and process.stderr is not None
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        selector.register(process.stderr, selectors.EVENT_READ)
        while selector.get_map() or process.poll() is None:
            if canceled.is_set():
                raise RuntimeFailure("canceled", "Coding CLI turn canceled")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeFailure("timeout", "Coding CLI turn exceeded its timeout")
            for key, _ in selector.select(min(remaining, 0.1)):
                part = os.read(key.fd, 16384)
                if not part:
                    selector.unregister(key.fileobj)
                elif key.fileobj is process.stderr:
                    stderr = (stderr + part)[-STDERR_BYTES:]
                else:
                    *lines, pending = (pending + part).split(b"\n")
                    if len(pending) > MAX_LINE_BYTES:
                        raise RuntimeFailure("invalid_output", "Codex event exceeds the size limit")
                    for event in parse_events(lines):
                        events.handle(event)
    for event in parse_events((pending,)):
        events.handle(event)
    return stderr


def stop_process_group(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        process.poll()
        return
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeFailure("cleanup_failed", "Coding CLI process did not exit after termination") from exc
