#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 4 ]]; then
    echo "Usage: bash scripts/sprite_phase4.sh ORGANIZATION SPRITE OWNER/REPO (--deploy-only | --demo | --policy FILE)" >&2
    exit 2
fi

organization=$1
sprite=$2
repository=$3
shift 3
case "$1" in
    --deploy-only|--demo)
        [[ $# == 1 ]] || exit 2
        ;;
    --policy)
        [[ $# == 2 ]] || exit 2
        set -- --policy-json "$(cat -- "$2")"
        ;;
    *)
        exit 2
        ;;
esac

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
fly_cli=${FLY_CLI:-$(command -v fly || command -v flyctl || printf '%s\n' "$HOME/.fly/bin/fly")}

tar -czf - --exclude=__pycache__ src/personal_agent | \
    "$fly_cli" sprites exec -o "$organization" -s "$sprite" --no-port-forward --stdin \
    -- python3 -c '
import hashlib
import os
import sys
import tarfile
from pathlib import Path
from uuid import uuid4

os.umask(0o077)
repository = sys.argv[1]
identifier = hashlib.sha256(repository.lower().encode()).hexdigest()[:16]
root = Path.home() / ".local/state/personal-agent/phase4" / identifier / uuid4().hex
root.mkdir(parents=True)
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz") as bundle:
    bundle.extractall(root, filter="data")
print(f"Deployed Phase 4 to {root}", flush=True)
if sys.argv[2:] == ["--deploy-only"]:
    sys.exit(0)
env = os.environ.copy()
env["PYTHONPATH"] = str(root / "src")
args = [sys.executable, "-m", "personal_agent.backlog_smoke", "--root", str(root), "--repo", repository]
os.execve(sys.executable, [*args, *sys.argv[2:]], env)
' "$repository" "$@"
