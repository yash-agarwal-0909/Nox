#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 3 ]]; then
    echo "Usage: bash scripts/sprite_phase1.sh ORGANIZATION SPRITE OWNER/REPO" >&2
    exit 2
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
organization=$1
sprite=$2
repository=$3
fly_cli=${FLY_CLI:-$(command -v fly || command -v flyctl || printf '%s\n' "$HOME/.fly/bin/fly")}

temp=$(mktemp -d)
service_name="personal-agent-phase1-$(python3 -c 'from uuid import uuid4; print(uuid4().hex[:12])')"
registered=false

cleanup() {
    local result=$?
    rm -f -- "$temp/source.tar.gz"
    rmdir -- "$temp"
    if [[ $registered == true ]]; then
        if (( result != 0 )); then
            "$fly_cli" sprites services status -o "$organization" -s "$sprite" "$service_name" || true
        fi
        if ! "$fly_cli" sprites services unregister -o "$organization" -s "$sprite" --yes "$service_name"; then
            printf 'Cleanup pending for test service %s\n' "$service_name" >&2
            result=1
        fi
    fi
    exit "$result"
}
trap cleanup EXIT

tar -czf "$temp/source.tar.gz" --exclude=__pycache__ \
    pyproject.toml README.md src/personal_agent scripts/phase1_smoke.py

"$fly_cli" sprites exec -o "$organization" -s "$sprite" --no-port-forward --stdin \
    -- python3 -c '
import os
import sys
import tarfile
from pathlib import Path

service = sys.argv[1]
root = Path.home() / ".local/state/personal-agent" / service
os.umask(0o077)
root.mkdir(parents=True)
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz") as bundle:
    bundle.extractall(root, filter="data")
(root / "config.toml").write_text(
    "state_dir = \"state\"\n",
    encoding="utf-8",
)
print(f"Deployed Phase 1 to {root}")
' "$service_name" < "$temp/source.tar.gz"

registered=true
"$fly_cli" sprites services register -o "$organization" -s "$sprite" --restart on-failure \
    "$service_name" -- /bin/sh -c '
        root="$HOME/.local/state/personal-agent/$1"
        export PYTHONPATH="$root/src"
        exec python3 -m personal_agent.main --config "$root/config.toml"
    ' personal-agent "$service_name"

sprite_probe() {
    "$fly_cli" sprites exec -o "$organization" -s "$sprite" --no-port-forward --no-stdin -- /bin/sh -c '
        root="$HOME/.local/state/personal-agent/$1"
        export PYTHONPATH="$root/src"
        exec python3 "$root/scripts/phase1_smoke.py" --config "$root/config.toml" --repo "$2" "$3"
    ' personal-agent "$service_name" "$repository" "$1"
}

sprite_probe before
"$fly_cli" sprites services status -o "$organization" -s "$sprite" "$service_name"
"$fly_cli" sprites services restart -o "$organization" -s "$sprite" --yes "$service_name"
sprite_probe after
