import json
from contextlib import contextmanager
from threading import Event, Lock, Thread

from .adapters.codex import ProcessRuntime, RuntimeFailure
from .backlog import Backlog
from .commands import run_command
from .config import Config
from .db import Store
from .github import GitHub
from .models import ControlError
from .worker import worker_lock


def lease_command(*args: str) -> None:
    result = run_command(["sprite-env", "keep-awake", *args], timeout=10)
    if result.exit_code:
        raise ControlError("sprite_lease_failed", "The Sprite did not accept the keep-awake command")


@contextmanager
def sprite_lease(on_loss):
    lease_command("--for", "10m")
    print("personal-agent: acquired Sprite keep-awake lease", flush=True)
    done = Event()

    def renew() -> None:
        while not done.wait(300):
            try:
                lease_command("--for", "10m")
            except ControlError:
                on_loss()
                print("personal-agent: Sprite keep-awake renewal failed", flush=True)
                return

    thread = Thread(target=renew, name="personal-agent-lease", daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join(timeout=11)
        try:
            lease_command("--release")
        except ControlError:
            print("personal-agent: Sprite keep-awake release failed; the bounded lease will expire", flush=True)
        else:
            print("personal-agent: released Sprite keep-awake lease", flush=True)


class Supervisor:
    def __init__(self, config: Config, store: Store, runtime: ProcessRuntime):
        self.config, self.store, self.runtime = config, store, runtime
        self.changed, self.stopping, self.lease_lost = Event(), Event(), Event()
        self.activity = SpriteActivity(config.sprite_lease, self.lease_lost, self.lose_lease)
        self.on_question = lambda: None
        self.reconciled_publication = False
        self.thread = Thread(target=self.run, name="personal-agent-supervisor", daemon=True)

    def start(self) -> None:
        self.thread.start()
        self.wake()

    def wake(self) -> None:
        self.changed.set()

    def stop(self) -> None:
        self.stopping.set()
        self.runtime.cancel_active()
        self.wake()
        self.thread.join(timeout=5)

    def lose_lease(self) -> None:
        self.lease_lost.set()
        self.runtime.cancel_active()

    def should_stop(self) -> bool:
        return self.stopping.is_set() or self.lease_lost.is_set()

    def run(self) -> None:
        while not self.stopping.is_set():
            self.changed.wait(timeout=60)
            self.changed.clear()
            if self.stopping.is_set():
                return
            while self.process_pending() and not self.stopping.wait(2):
                pass

    def process_pending(self) -> bool:
        """Return true when a live worker owns the lock and the pass should be retried."""
        if self.stopping.is_set():
            return False
        try:
            with worker_lock(self.config):
                interrupted = self.store.recover_interrupted()
                if interrupted:
                    print(f"personal-agent: paused {interrupted} interrupted worker jobs", flush=True)
                if not self.reconciled_publication:
                    self.store.retry_interrupted_publication()
                    self.reconciled_publication = True
                if self.store.runtime_hold() is None:
                    self.run_backlogs()
        except ControlError as exc:
            if exc.code == "worker_busy":
                return True
            print(f"personal-agent: automatic recovery paused ({exc.code})", flush=True)
        return False

    def run_backlogs(self) -> None:
        for identifier, policy in self.store.pending_automatic():
            if self.stopping.is_set():
                return
            try:
                def record(*, acquired: bool) -> None:
                    self.store.lease_event(identifier, acquired=acquired)

                with self.activity.hold(record):
                    report = Backlog(
                        self.config, self.store, GitHub.discover(), self.runtime, should_stop=self.should_stop,
                        on_question=self.on_question,
                    ).run(identifier, json.loads(policy))
                if self.stopping.is_set():
                    return
                if self.lease_lost.is_set():
                    raise ControlError("sprite_lease_failed", "The keep-awake lease could not be renewed")
                if report["failures"]:
                    code = next(iter(report["failures"].values()))
                    if code == "github_transport_error" and self.store.schedule_backlog_retry(identifier):
                        continue
                    self.store.supervisor_error(identifier, code)
                    if code in {"auth_required", "limit_reached", "tool_denied"}:
                        return
                else:
                    self.store.clear_backlog_retry(identifier)
            except (ControlError, RuntimeFailure, OSError) as exc:
                if self.stopping.is_set():
                    return
                code = exc.kind if isinstance(exc, RuntimeFailure) else exc.code if isinstance(exc, ControlError) else "supervisor_io_error"
                if code in {"github_transport_error", "timeout"} and self.store.schedule_backlog_retry(identifier):
                    continue
                self.store.supervisor_error(identifier, code)
                print(f"personal-agent: automatic delegation paused ({code})", flush=True)
                if code in {"auth_required", "limit_reached", "tool_denied", "sprite_lease_failed"}:
                    return


class SpriteActivity:
    """Share the Sprite's single keep-awake lease across work and contact collection."""

    def __init__(self, enabled: bool, lost: Event, on_loss):
        self.enabled, self.lost, self.on_loss = enabled, lost, on_loss
        self.lock = Lock()
        self.users = 0
        self.lease = None

    @contextmanager
    def hold(self, record=lambda **_: None):
        if not self.enabled:
            yield
            return
        with self.lock:
            if not self.users:
                self.lost.clear()
                self.lease = sprite_lease(self.on_loss)
                self.lease.__enter__()
            if self.lost.is_set():
                raise ControlError("sprite_lease_failed", "The keep-awake lease could not be renewed")
            self.users += 1
        try:
            record(acquired=True)
            yield
        finally:
            with self.lock:
                self.users -= 1
                if not self.users:
                    self.lease.__exit__(None, None, None)
                    self.lease = None
            record(acquired=False)
