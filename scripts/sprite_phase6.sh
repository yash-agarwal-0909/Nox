#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 4 ]]; then
    echo "Usage: bash scripts/sprite_phase6.sh ORGANIZATION SPRITE OWNER/REPO (--demo | --verify DELEGATION_ID | --deploy-only)" >&2
    exit 2
fi

organization=$1
sprite=$2
repository=$3
shift 3
if [[ $1 == --verify && $# == 2 ]]; then
    # Give the registered service time to work with no controller connection.
    sleep 60
fi
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
fly_cli=${FLY_CLI:-$(command -v fly || command -v flyctl || printf '%s\n' "$HOME/.fly/bin/fly")}

tar -czf - --exclude=__pycache__ --exclude='*.egg-info' src/personal_agent install.sh uninstall.sh instructions skills | \
    "$fly_cli" sprites exec -o "$organization" -s "$sprite" --no-port-forward --stdin \
    -- python3 -c '
import os
import sys
import tarfile
from pathlib import Path
from uuid import uuid4

os.umask(0o077)
root = Path.home() / ".local/state/personal-agent/phase6" / uuid4().hex
root.mkdir(parents=True)
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz") as bundle:
    bundle.extractall(root, filter="data")
print(f"Deployed Phase 6 to {root}", flush=True)
if sys.argv[2:] == ["--deploy-only"]:
    sys.exit(0)
env = os.environ.copy()
env["PYTHONPATH"] = str(root / "src")
args = [sys.executable, "-m", "personal_agent.install_smoke", "--root", str(root), "--repo", sys.argv[1]]
os.execve(sys.executable, [*args, *sys.argv[2:]], env)
' "$repository" "$@"
