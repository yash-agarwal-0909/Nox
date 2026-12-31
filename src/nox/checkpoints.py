"""Explicit checkpoint creation and read-only comparisons in a Sprite shell."""

import json
import os
import re
import subprocess
from pathlib import Path

from .config import Config
from .models import ControlError
from .worker import worker_lock


CHECKPOINT_ROOT = Path("/.sprite/checkpoints")
CHECKPOINT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")


def create_checkpoint(config: Config, comment: str) -> None:
    if not os.isatty(0) or not os.isatty(1):
        raise ControlError("checkpoint_shell_required", "Open a direct interactive Sprite SSH shell for checkpoint creation")
    if not comment.strip() or not comment.isprintable():
        raise ControlError("invalid_checkpoint_comment", "Use a nonempty, printable checkpoint comment")
    with worker_lock(config):
        try:
            subprocess.run(["sprite-env", "checkpoints", "create", "--comment", comment],
                           check=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ControlError("checkpoint_create_failed", "Check Fly's checkpoint list before retrying") from exc


def mounted_checkpoints() -> dict[str, Path]:
    if not CHECKPOINT_ROOT.is_dir():
        return {}
    return {
        path.name: path for path in CHECKPOINT_ROOT.iterdir()
        if CHECKPOINT_ID.fullmatch(path.name) and not path.is_symlink() and path.is_dir()
        and os.statvfs(path).f_flag & os.ST_RDONLY
    }


def inspect_checkpoints(args) -> int:
    mounts = mounted_checkpoints()
    if args.checkpoint_action == "list":
        print(json.dumps({"mounted_read_only": sorted(mounts)}, indent=2))
        return 0
    mount = mounts.get(args.checkpoint_id)
    if mount is None:
        raise ControlError("checkpoint_mount_unavailable", "This checkpoint is not mounted read-only on the Sprite")
    path = args.path
    if path.anchor != "/" or ".." in path.parts or path.is_relative_to(CHECKPOINT_ROOT):
        raise ControlError("invalid_checkpoint_path", "Use an absolute path to a file in the live Sprite filesystem")
    try:
        saved = (mount / path.relative_to("/")).resolve(strict=True)
        live = path.resolve(strict=True)
    except OSError as exc:
        raise ControlError("checkpoint_file_unavailable", "The file must exist in both the checkpoint and live filesystem") from exc
    if (not saved.is_relative_to(mount.resolve()) or live.is_relative_to(CHECKPOINT_ROOT.resolve())
            or not saved.is_file() or not live.is_file()):
        raise ControlError("invalid_checkpoint_path", "Select regular files within the checkpoint and live filesystem")
    return subprocess.run(["diff", "-u", "--", str(saved), str(live)], check=False).returncode
