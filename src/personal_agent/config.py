import os
import re
import stat
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .contact_policy import ContactPolicy


REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
CodingRuntime = Literal["codex", "claude"]


class ConfigError(ValueError):
    pass


def valid_repository(value: object) -> bool:
    return (
        isinstance(value, str)
        and REPOSITORY.fullmatch(value) is not None
        and value.split("/")[1] not in {".", ".."}
    )


def xdg_path(variable: str, fallback: str) -> Path:
    value = Path(os.environ[variable]) if os.environ.get(variable) else Path.home() / fallback
    return value if value.is_absolute() else Path.home() / fallback


def default_config_path() -> Path:
    if override := os.environ.get("PERSONAL_AGENT_CONFIG"):
        return Path(override).expanduser().absolute()
    return xdg_path("XDG_CONFIG_HOME", ".config") / "personal-agent" / "config.toml"


@dataclass(frozen=True, slots=True)
class Config:
    state_dir: Path
    runtime: Literal["fake", "codex", "claude"] = "fake"
    git_transport: Literal["https-gh", "https", "ssh"] = "https-gh"
    automatic: bool = False
    sprite_lease: bool = False
    contact: ContactPolicy | None = None
    settings_dir: Path | None = None

    @property
    def socket_path(self) -> Path:
        return self.state_dir / "control.sock"

    @classmethod
    def load(cls, path: Path) -> "Config":
        path = path.expanduser()
        try:
            with path.open("rb") as file:
                data = tomllib.load(file)
                info = os.fstat(file.fileno())
        except OSError as exc:
            raise ConfigError(f"Cannot read config at {path}: {exc.strerror}") from exc
        except ValueError as exc:
            raise ConfigError("Config must be valid UTF-8 TOML") from exc

        # Accept legacy profiles without requiring owners to rewrite their config.
        data.pop("allowed_repositories", None)
        if data.keys() - {"state_dir", "runtime", "git_transport", "automatic", "sprite_lease",
                          "contact"}:
            raise ConfigError("Unknown configuration field")
        runtime = data.get("runtime", "fake")
        if runtime not in ("fake", "codex", "claude"):
            raise ConfigError("runtime must be fake, codex, or claude")
        git_transport = data.get("git_transport", "https-gh")
        if git_transport not in ("https-gh", "https", "ssh"):
            raise ConfigError("git_transport must be https-gh, https, or ssh")
        automatic, sprite_lease = data.get("automatic", False), data.get("sprite_lease", False)
        if type(automatic) is not bool or type(sprite_lease) is not bool:
            raise ConfigError("automatic and sprite_lease must be booleans")
        if (automatic and runtime == "fake") or (sprite_lease and not automatic):
            raise ConfigError("Automatic execution requires a coding CLI, and Sprite leases require automatic execution")

        state_dir = data.get("state_dir")
        if state_dir is None:
            state_name = "personal-agent-claude" if runtime == "claude" else "personal-agent"
            state = xdg_path("XDG_STATE_HOME", ".local/state") / state_name
        else:
            if not isinstance(state_dir, str) or not state_dir.strip() or "\x00" in state_dir:
                raise ConfigError("state_dir must be a non-empty path")
            try:
                state = path.parent / Path(state_dir).expanduser()
            except RuntimeError as exc:
                raise ConfigError("state_dir contains an unknown home directory") from exc
        contact = None
        if "contact" in data:
            if not automatic or not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise ConfigError("Automatic contact requires an owner-only automatic agent config")
            try:
                contact = ContactPolicy.parse(data["contact"])
            except ValueError as exc:
                raise ConfigError(str(exc)) from exc
        return cls(state.absolute(), runtime, git_transport, automatic, sprite_lease,
                   contact, path.absolute().parent)
