import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import tomllib
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .commands import run_command
from .config import Config, ConfigError, default_config_path, xdg_path
from .db import MIGRATIONS, Store
from .models import ControlError
from .setup import configure
from .worker import worker_lock


BEGIN = b"\n<!-- nox:begin -->\n"
END = b"<!-- nox:end -->\n"
SKILLS = ("nox-plan", "nox-delegate", "nox-clarify", "nox-status", "nox-manager")
ENTRIES = {"nox": "cli", "nox-service": "main", "nox-backlog": "backlog"}


@dataclass(frozen=True, slots=True)
class Layout:
    home: Path
    data: Path
    codex: Path
    config: Path

    @classmethod
    def current(cls) -> "Layout":
        home = Path.home()
        return cls(home, xdg_path("XDG_DATA_HOME", ".local/share") / "nox",
                   Path(os.environ.get("CODEX_HOME", str(home / ".codex"))).expanduser().absolute(), default_config_path())

    @property
    def manifest(self) -> Path:
        return self.data / "installation.json"

    def binary(self, name: str) -> Path:
        return self.home / ".local/bin" / name

    def skill(self, name: str) -> Path:
        return self.home / ".agents/skills" / name / "SKILL.md"


def file_bytes(path: Path) -> bytes | None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ConfigError(f"Expected a regular file at {path}")
    return path.read_bytes() if path.exists() else None


def write_file(path: Path, content: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".nox-", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fchmod(handle.fileno(), mode)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def remove_block(content: bytes) -> tuple[bytes, bool]:
    if content.count(BEGIN) == content.count(END) == 0:
        return content, False
    if content.count(BEGIN) != 1 or content.count(END) != 1:
        raise ConfigError("The nox guidance markers are incomplete or duplicated")
    start = content.index(BEGIN)
    end = content.find(END, start + len(BEGIN))
    if end < 0:
        raise ConfigError("The nox guidance markers are out of order")
    return content[:start] + content[end + len(END):], True


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def selected_guidance(layout: Layout, manifest: dict) -> Path:
    default = layout.codex / "AGENTS.md"
    override = layout.codex / "AGENTS.override.md"
    active = override if file_bytes(override) else default
    old = manifest.get("guidance")
    if old and Path(old) != active:
        raise ConfigError("The active Codex guidance file changed. Uninstall the managed block before reinstalling.")
    return active


def existing_manifest(layout: Layout) -> dict:
    raw = file_bytes(layout.manifest)
    if raw is None:
        return {}
    result = json.loads(raw)
    if not isinstance(result, dict) or result.get("format") != 1:
        raise ConfigError("Unrecognized nox installation manifest")
    return result


def release_id(source: Path) -> str:
    package = source / "src/nox"
    inventory = b"".join(str(path.relative_to(package)).encode() + b"\0" + path.read_bytes()
                         for path in sorted(package.rglob("*.py")))
    if not inventory:
        raise ConfigError("Installer cannot find the nox package source")
    return digest(inventory)[:20]


def install(layout: Layout, source: Path, automatic: bool, lease: bool,
            *, claude_skills: bool = False) -> dict:
    manifest = existing_manifest(layout)
    guidance = selected_guidance(layout, manifest)
    old_guidance = file_bytes(guidance)
    old_content, owns_block = remove_block(old_guidance or b"")
    if owns_block and not manifest:
        raise ConfigError("Found a managed guidance block without an installation manifest")
    block = BEGIN + (source / "instructions/codex-global.md").read_bytes().rstrip(b"\n") + b"\n" + END
    if owns_block:
        start = old_guidance.index(BEGIN)
        end = old_guidance.index(END, start + len(BEGIN)) + len(END)
        new_guidance = old_guidance[:start] + block + old_guidance[end:]
    else:
        new_guidance = old_content + block
    revision = release_id(source)
    release = layout.data / "releases" / revision
    python = layout.data / ".venv/bin/python"
    files = {layout.skill(name): ((source / "skills" / name / "SKILL.md").read_bytes(), 0o600) for name in SKILLS}
    claude_root = manifest.get("claude_skill_root")
    if claude_skills and not claude_root:
        claude_home = Path(os.environ.get("CLAUDE_CONFIG_DIR", str(layout.home / ".claude"))).expanduser().absolute()
        claude_root = str(claude_home / "skills")
    if claude_root:
        files.update({Path(claude_root) / name / "SKILL.md": files[layout.skill(name)] for name in SKILLS})
    for name, module in ENTRIES.items():
        wrapper = (f"#!/bin/sh\nexport PYTHONPATH={shlex.quote(str(release / 'src'))}\n"
                   f"exec {shlex.quote(str(python))} -m nox.{module} \"$@\"\n")
        files[layout.binary(name)] = (wrapper.encode(), 0o700)
    for path in files:
        current = file_bytes(path)
        if current is not None and manifest.get("files", {}).get(str(path)) != digest(current):
            raise ConfigError(f"Refusing to replace an unowned or modified file at {path}")

    config = configure(layout.config, automatic=automatic, sprite_lease=lease)
    config.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with worker_lock(config):
        db = Store(config.state_dir / "state.sqlite3")
        if db.path.exists():
            with closing(db.connect()) as connection:
                if connection.execute("PRAGMA user_version").fetchone()[0] < len(MIGRATIONS):
                    backup = layout.data / "backups" / f"state-{uuid4().hex}.sqlite3"
                    backup.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    with closing(sqlite3.connect(backup)) as destination:
                        connection.backup(destination)
        db.migrate()
        db.bind_runtime(config.runtime)
        if not python.is_file():
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(layout.data / ".venv")], check=True)
        if not release.exists():
            release.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=release.parent, prefix=".install-") as staging:
                target = Path(staging) / "release"
                shutil.copytree(source / "src", target / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
                os.rename(target, release)
        if old_guidance is not None and old_guidance != new_guidance and not manifest:
            write_file(layout.data / "backups" / f"{guidance.name}.original", old_guidance)
        if new_guidance != old_guidance:
            mode = stat.S_IMODE(guidance.stat().st_mode) if old_guidance is not None else 0o600
            write_file(guidance, new_guidance, mode)
        for path, (content, mode) in files.items():
            if file_bytes(path) != content:
                write_file(path, content, mode)
        result = {
            **manifest, "format": 1, "revision": revision, "guidance": str(guidance),
            "guidance_created": manifest.get("guidance_created", old_guidance is None),
            "files": {str(path): digest(content) for path, (content, _) in files.items()},
            "service": manifest.get("service", f"nox-{uuid4().hex[:12]}"),
        }
        if claude_root:
            result["claude_skill_root"] = claude_root
        write_file(layout.manifest, json.dumps(result, indent=2).encode())
        return result


def sprite_service(*args: str) -> None:
    result = run_command(["sprite-env", "service", *args], timeout=30)
    if result.exit_code:
        raise ControlError("sprite_service_error", f"Sprite service {args[0]} exited with status {result.exit_code}")


def register(layout: Layout, manifest: dict) -> None:
    name = manifest["service"]
    config = Config.load(layout.config)
    with worker_lock(config):
        deployed = manifest.get("registered_revision")
        if deployed is None:
            environment = ("--env", f"CODEX_HOME={layout.codex}") if os.environ.get("CODEX_HOME") else ()
            sprite_service("register", name, "--restart", "on-failure", *environment, "--", str(layout.binary("nox-service")),
                           "--config", str(layout.config))
        elif deployed != manifest["revision"]:
            sprite_service("restart", name)
        manifest["registered_revision"] = manifest["revision"]
        write_file(layout.manifest, json.dumps(manifest, indent=2).encode())


# Retained for upgrades from the previous on-disk layout.
LEGACY_NAME = "personal-agent"


def legacy_layout(layout: Layout) -> Layout:
    return Layout(layout.home, layout.data.with_name(LEGACY_NAME), layout.codex,
                  layout.config.parent.with_name(LEGACY_NAME) / "config.toml")


def prepare_legacy_upgrade(layout: Layout) -> tuple[Layout, str]:
    legacy = legacy_layout(layout)
    manifest = existing_manifest(legacy)
    revision = manifest.get("registered_revision") or manifest.get("revision")
    if not isinstance(revision, str) or len(revision) != 20 or any(c not in "0123456789abcdef" for c in revision):
        raise ConfigError("Could not identify the previous installed release")
    if os.environ.get("NOX_CONFIG"):
        raise ConfigError("Run the upgrade with the default NOX profile")
    profile = file_bytes(legacy.config)
    if profile is None:
        raise ConfigError("The previous profile is missing")
    data = tomllib.loads(profile.decode())
    config = Config.load(legacy.config)
    state = config.state_dir
    if "state_dir" not in data:
        # Keep existing worktrees at their original absolute paths so they can resume.
        state = state.with_name(LEGACY_NAME + ("-claude" if config.runtime == "claude" else ""))
        profile = f"state_dir = {json.dumps(str(state))}\n".encode() + profile
    else:
        configured = Path(data["state_dir"]).expanduser()
        if not configured.is_absolute() and (layout.config.parent / configured).absolute() != state:
            profile, count = re.subn(rb"(?m)^[ \t]*state_dir[ \t]*=[^\r\n]*",
                                    lambda _: f"state_dir = {json.dumps(str(state))}".encode(), profile, count=1)
            if not count or tomllib.loads(profile.decode()).get("state_dir") != str(state):
                raise ConfigError("Set an absolute state_dir in the previous profile before the upgrade")
    settings = {layout.config: profile}
    for old_name, new_name in (("discord.toml", "discord.toml"), ("voice-test.toml", "voice.toml")):
        if (raw := file_bytes(legacy.config.with_name(old_name))) is not None:
            settings[layout.config.with_name(new_name)] = raw
    for path, data in settings.items():
        if (current := file_bytes(path)) is not None and current != data:
            raise ConfigError(f"Refusing to replace existing NOX settings at {path}")
    for path, data in settings.items():
        if not path.exists():
            write_file(path, data)
    return legacy, revision


def remove_legacy_install(legacy: Layout, revision: str) -> None:
    # The previous release owns the old wrappers, skills, guidance block and service registration.
    module = LEGACY_NAME.replace("-", "_") + ".installer"
    env = os.environ | {"PYTHONPATH": str(legacy.data / "releases" / revision / "src")}
    env.pop("NOX_CONFIG", None)
    env.pop(LEGACY_NAME.replace("-", "_").upper() + "_CONFIG", None)
    subprocess.run([str(legacy.data / ".venv/bin/python"), "-B", "-m", module, "--uninstall"],
                   env=env, check=True)


def uninstall(layout: Layout) -> list[str]:
    manifest = existing_manifest(layout)
    if not manifest:
        return []
    if manifest.get("registered_revision"):
        config = Config.load(layout.config)
        with worker_lock(config):
            sprite_service("unregister", manifest["service"])
    left = []
    paths = [*(layout.binary(name) for name in ENTRIES), *(layout.skill(name) for name in SKILLS)]
    if root := manifest.get("claude_skill_root"):
        paths.extend(Path(root) / name / "SKILL.md" for name in SKILLS)
    for path in paths:
        current = file_bytes(path)
        if current is not None:
            if manifest["files"].get(str(path)) == digest(current):
                path.unlink()
            else:
                left.append(str(path))
    guidance = Path(manifest["guidance"])
    if guidance in {layout.codex / "AGENTS.md", layout.codex / "AGENTS.override.md"}:
        current = file_bytes(guidance)
        if current is not None:
            remaining, found = remove_block(current)
            if found:
                if not remaining and manifest["guidance_created"]:
                    guidance.unlink()
                else:
                    write_file(guidance, remaining, stat.S_IMODE(guidance.stat().st_mode))
    layout.manifest.unlink()
    return left


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install or uninstall the current user's NOX")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--register", action="store_true", help="Register the process-only Sprite service")
    parser.add_argument("--migrate", action="store_true", help="Upgrade the previous install and keep its jobs and settings")
    parser.add_argument("--manual", action="store_true", help="Leave jobs under explicit one-shot control")
    parser.add_argument("--claude-skills", action="store_true", help="Also install matching Claude Code skills")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args(argv)
    os.umask(0o077)
    layout = Layout.current()
    try:
        if args.uninstall:
            print(json.dumps({"removed": True, "modified_files_retained": uninstall(layout)}, indent=2))
            return 0
        if not args.source:
            parser.error("Installation requires --source")
        if sys.version_info < (3, 11) or any(not shutil.which(command) for command in ("git", "codex")):
            raise ConfigError("Installation requires Python 3.11+, Git and the official Codex CLI")
        if args.register and (args.manual or not shutil.which("sprite-env")):
            raise ConfigError("Sprite service registration needs automatic execution and sprite-env")
        migration = None
        if args.migrate:
            if not args.register:
                raise ConfigError("The upgrade requires --register")
            migration = prepare_legacy_upgrade(layout)
        elif legacy_layout(layout).manifest.is_file():
            raise ConfigError("An older installation exists. Rerun with --register --migrate to keep its jobs and settings.")
        config_exists = layout.config.is_file()
        automatic = not args.manual
        lease = Config.load(layout.config).sprite_lease if config_exists else args.register
        if args.register and not lease:
            raise ConfigError("Enable sprite_lease in the existing automatic config before registration")
        manifest = install(layout, args.source, automatic, lease, claude_skills=args.claude_skills)
        if args.register:
            if migration:
                remove_legacy_install(*migration)
            register(layout, existing_manifest(layout))
        print(json.dumps({"installed": True, "cli": str(layout.binary("nox")),
                          "service_binary": str(layout.binary("nox-service")), "service": manifest["service"],
                          "registered": bool(manifest.get("registered_revision"))}, indent=2))
        return 0
    except (ConfigError, ControlError, OSError, ValueError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        print(f"nox installer: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
