import argparse
import fcntl
import os
import signal
import socket
import sqlite3
import stat
import sys
from pathlib import Path

from .adapters.fake import FakeRuntime
from .adapters.runtime import coding_runtime
from .api import ControlAPI, ControlServer
from .config import Config, ConfigError, default_config_path
from .db import Store
from .discord_clarification import Discord
from .discord_interactions import start_receiver
from .models import ControlError
from .outreach import Outreach
from .supervisor import Supervisor


def clear_stale_socket(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid():
        raise ConfigError("The configured control socket path is occupied by another file")
    path.unlink()


def serve(config: Config) -> None:
    if not hasattr(socket, "SO_PEERCRED"):
        raise ConfigError("Linux Unix socket peer credentials are required")
    if len(os.fsencode(config.socket_path)) > 107:
        raise ConfigError("The state directory path is too long for a Linux control socket")
    config.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = config.state_dir.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ConfigError("The state directory must belong to the service user and have mode 0700")

    lock = os.open(config.state_dir / "service.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ConfigError("A service is already using this state directory") from exc

        store = Store(config.state_dir / "state.sqlite3")
        store.migrate()
        store.bind_runtime(config.runtime)
        clear_stale_socket(config.socket_path)
        runtime = FakeRuntime() if config.runtime == "fake" else coding_runtime(config.runtime)
        supervisor = Supervisor(config, store, runtime) if config.automatic else None
        outreach = Outreach(config, store, supervisor.activity) if supervisor and config.contact else None
        if outreach:
            supervisor.on_question = outreach.wake

        def wake() -> None:
            if supervisor:
                supervisor.wake()
            if outreach:
                outreach.wake()

        api = ControlAPI(config, store, runtime, wake=wake)
        stopping = False

        def stop(_signum, _frame):
            nonlocal stopping
            stopping = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        with ControlServer(config.socket_path, api) as server:
            interactions = None
            try:
                config.socket_path.chmod(0o600)
                print("nox control service ready", flush=True)
                if supervisor:
                    supervisor.start()
                if outreach:
                    if config.contact.sip_destination:
                        discord = Discord.load(config.settings_dir / "discord.toml",
                                               default_recipient=config.contact.discord_recipient)
                        if discord.application_public_key and discord.recipient == config.contact.discord_recipient:
                            interactions = start_receiver(config, discord.application_public_key,
                                                          discord.recipient, outreach.wake)
                            outreach.interactions_enabled = True
                    outreach.start()
                while not stopping:
                    server.handle_request()
            finally:
                if interactions:
                    interactions.shutdown()
                    interactions.server_close()
                if outreach and outreach.thread.is_alive():
                    outreach.stop()
                if supervisor and supervisor.thread.is_alive():
                    supervisor.stop()
                config.socket_path.unlink(missing_ok=True)
    finally:
        os.close(lock)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the private NOX service")
    parser.add_argument("--config", type=Path, default=default_config_path())
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        serve(Config.load(args.config))
    except (ConfigError, ControlError, OSError, sqlite3.Error) as exc:
        print(f"nox service: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
