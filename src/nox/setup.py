import os
import shutil
from importlib.util import find_spec
from pathlib import Path

from .adapters.runtime import coding_runtime
from .api import request
from .config import CodingRuntime, Config, ConfigError, default_config_path, valid_repository
from .discord_clarification import Discord
from .git import Git
from .github import GitHub
from .models import ControlError


def configure(path: Path, *, automatic: bool, sprite_lease: bool,
              runtime: CodingRuntime = "codex") -> Config:
    if sprite_lease and not automatic:
        raise ConfigError("Sprite leases require automatic execution")
    path = path.expanduser()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    text = (f"runtime = '{runtime}'\nautomatic = {str(automatic).lower()}\nsprite_lease = {str(sprite_lease).lower()}\n")
    try:
        file = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        current = Config.load(path)
        if current.runtime != runtime or current.automatic != automatic or current.sprite_lease != sprite_lease:
            raise ConfigError("Configuration exists with different settings. Edit that file to approve changes.") from None
    else:
        with os.fdopen(file, "w", encoding="utf-8") as handle:
            handle.write(text)
    return Config.load(path)


def doctor(config: Config, *, connectors: bool, repository: str | None = None) -> dict:
    if repository is not None and not valid_repository(repository):
        raise ConfigError("Expected a GitHub OWNER/REPO")
    runtime = "claude" if config.runtime == "claude" else "codex"
    status = coding_runtime(runtime).check_available()
    report = {"git": bool(shutil.which("git")), runtime: status.available,
              f"{runtime}_version": status.version, f"{runtime}_auth": status.auth,
              "sprite_env": bool(shutil.which("sprite-env")), "control_ready": False}
    try:
        report["control_ready"] = request(config.socket_path, {"op": "health"}, timeout=5)["ready"]
    except ControlError as exc:
        report["control_failure"] = exc.code
    settings = (config.settings_dir or default_config_path().parent) / "discord.toml"
    if config.contact or settings.exists():
        try:
            approved_recipient = config.contact.discord_recipient if config.contact else None
            discord = Discord.load(settings, default_recipient=approved_recipient)
            report["discord_transport"] = "connector" if discord.token is None else "direct"
            if config.contact:
                report["automatic_discord_configured"] = discord.recipient == approved_recipient
                report["automatic_discord_server_channel_configured"] = bool(config.contact.discord_channel)
            if connectors and discord.token is None:
                try:
                    discord.discover_gateway()
                    report["discord_connector_discovered"] = True
                except ControlError as exc:
                    report["discord_connector_discovered"] = False
                    report["discord_connector_failure"] = exc.code
        except ConfigError:
            report["discord_config_failure"] = "discord_config_invalid"
            if config.contact:
                report["automatic_discord_configured"] = False
    report["default_contact_mode"] = config.contact.effective_default if config.automatic and config.contact else "local"
    if config.contact:
        report["contact_timezone"] = config.contact.timezone.key
        report["contact_all_day"] = config.contact.window_start == config.contact.window_end
        if config.contact.sip_destination:
            report["automatic_voice_configured"] = False
            if find_spec("aiohttp") is not None:
                try:
                    from .voice_receiver import Settings
                    settings = Settings.load(config.settings_dir / "voice.toml")
                    report["automatic_voice_configured"] = settings.destination == config.contact.sip_destination
                except (ControlError, ImportError):
                    pass
    if connectors or repository is not None:
        report["github_connector_discovered"] = False
        try:
            github = GitHub.discover()
            report["github_connector_discovered"] = True
            if repository is not None:
                repo = github.repository(repository)
                git = Git.github(repo.name, config.git_transport)
                found = git.branch_sha(config.state_dir, repo.default_branch, configured=False)
                report["verified_repositories"] = [repo.name] if found else []
        except ControlError as exc:
            report["connector_failure"] = exc.code
    report["ready"] = (report["git"] and report[runtime] and report["control_ready"]
                       and (not config.sprite_lease or report["sprite_env"])
                       and (not connectors or report["github_connector_discovered"])
                       and (repository is None or bool(report.get("verified_repositories"))))
    return report
