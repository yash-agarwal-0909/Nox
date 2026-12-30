#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 2 ]]; then
    echo "Usage: bash scripts/sprite_phase2.sh ORGANIZATION SPRITE" >&2
    exit 2
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
organization=$1
sprite=$2
fly_cli=${FLY_CLI:-$(command -v fly || command -v flyctl || printf '%s\n' "$HOME/.fly/bin/fly")}
probe_name="personal-agent-phase2-$(python3 -c 'from uuid import uuid4; print(uuid4().hex[:12])')"

tar -czf - --exclude=__pycache__ src/personal_agent | \
    "$fly_cli" sprites exec -o "$organization" -s "$sprite" --no-port-forward --stdin \
    -- python3 -c '
import os
import sys
import tarfile
from pathlib import Path

os.umask(0o077)
root = Path.home() / ".local/state/personal-agent" / sys.argv[1]
root.mkdir(parents=True)
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz") as bundle:
    bundle.extractall(root, filter="data")
print(f"Deployed Phase 2 to {root}", flush=True)
env = os.environ.copy()
env["PYTHONPATH"] = str(root / "src")
os.execve(sys.executable, [sys.executable, "-m", "personal_agent.codex_smoke", "--root", str(root)], env)
' "$probe_name"
