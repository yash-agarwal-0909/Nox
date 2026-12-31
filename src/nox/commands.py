import os
import selectors
import signal
import subprocess
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from .models import ControlError


_worker_fds: ContextVar[tuple[int, ...]] = ContextVar("worker_fds", default=())


@contextmanager
def hold_worker_lock_in_children(descriptor: int):
    token = _worker_fds.set((descriptor,))
    try:
        yield
    finally:
        _worker_fds.reset(token)


def worker_lock_fds() -> tuple[int, ...]:
    return _worker_fds.get()


@dataclass(frozen=True, slots=True)
class CommandResult:
    exit_code: int
    stdout: bytes


def run_command(
    argv: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None,
    timeout: int = 30, max_output: int = 1024 * 1024,
) -> CommandResult:
    """Run approved argv with bounded output and a deadline for its process group."""
    try:
        process = subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=worker_lock_fds(),
        )
    except OSError as exc:
        raise ControlError("command_unavailable", "Could not start the requested command") from exc
    deadline = time.monotonic() + timeout
    output = bytearray()
    assert process.stdout is not None
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while selector.get_map() or process.poll() is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ControlError("command_timeout", "The command exceeded its deadline")
                for key, _ in selector.select(min(remaining, 0.1)):
                    data = os.read(key.fd, 16384)
                    if not data:
                        selector.unregister(key.fileobj)
                    else:
                        output.extend(data)
                        if len(output) > max_output:
                            raise ControlError("output_limit", "The command exceeded its output limit")
        return CommandResult(process.returncode, bytes(output))
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired as exc:
            raise ControlError("command_cleanup_failed", "The command did not stop after termination") from exc
        raise
    finally:
        process.stdout.close()
