#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 3 || ( $3 != --verify && $3 != --install ) ]]; then
    echo "Usage: bash scripts/sprite_phase9.sh ORGANIZATION SPRITE (--verify | --install)" >&2
    exit 2
fi
organization=$1
sprite=$2
mode=$3
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
fly_cli=${FLY_CLI:-$(command -v fly || command -v flyctl || printf '%s\n' "$HOME/.fly/bin/fly")}

tar -czf - --exclude=__pycache__ --exclude="*.egg-info" src/personal_agent tests scripts/sprite_preflight.py install.sh instructions skills | \
    "$fly_cli" sprites exec -o "$organization" -s "$sprite" --no-port-forward --stdin \
    -- python3 -B -c '
import json
import os
import subprocess
import sys
import tarfile
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

os.umask(0o077)
data = Path.home() / ".local/state/personal-agent"
root = data / "phase9" / uuid4().hex
root.mkdir(parents=True)
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz") as bundle:
    bundle.extractall(root, filter="data")
print(f"Deployed Phase 9 to {root}", flush=True)
env = os.environ | {"PYTHONPATH": str(root / "src")}
if sys.argv[1] == "--verify":
    optional_python = data / "phase8-receiver-env" / "bin/python"
    executable = str(optional_python) if optional_python.is_file() else sys.executable
    result = subprocess.run([executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
                            cwd=root, env=env)
    sys.exit(result.returncode)

sys.path.insert(0, str(root / "src"))
from personal_agent.api import request
from personal_agent.config import Config, default_config_path
from personal_agent.db import Store
from personal_agent.installer import Layout, release_id
from personal_agent.models import ControlError
from personal_agent.worker import worker_lock

config = Config.load(default_config_path())
if not config.automatic or not config.sprite_lease:
    raise SystemExit("Expected the existing automatic Sprite installation")
store = Store(config.state_dir / "state.sqlite3")
with closing(store.connect()) as db:
    outstanding = db.execute(
        "SELECT count(*) FROM jobs WHERE status IN (?, ?, ?)",
        ("queued", "running", "ready_for_pr"),
    ).fetchone()[0]
    jobs = db.execute("SELECT id, session_id, pr_url FROM jobs ORDER BY id").fetchall()
    previous = [tuple(job) for job in jobs]
if outstanding:
    raise SystemExit("Wait for active jobs to reach a safe stopping point before upgrading")

before = request(config.socket_path, {"op": "health"}, timeout=5)
if not before["ready"]:
    raise SystemExit("Expected the current Sprite service to be ready before upgrade")
manifest = Layout.current().manifest
revision = release_id(root)
restart_expected = json.loads(manifest.read_text())["registered_revision"] != revision
subprocess.run(["bash", "install.sh", "--register"], cwd=root, env=env, check=True)
deadline = time.monotonic() + 30
while time.monotonic() < deadline:
    try:
        after = request(config.socket_path, {"op": "health"}, timeout=2)
    except ControlError:
        time.sleep(0.25)
        continue
    restarted = before["instance_id"] != after["instance_id"]
    if after.get("ready") and "runtime_hold" in after and (restarted or not restart_expected):
        break
    time.sleep(0.25)
else:
    raise SystemExit("The upgraded Sprite service did not report readiness")
with closing(store.connect()) as db:
    current = {tuple(job) for job in db.execute("SELECT id, session_id, pr_url FROM jobs")}
if not set(previous).issubset(current):
    raise SystemExit("A persisted job, session, or PR changed during the upgrade")
with worker_lock(config):
    pass
print(json.dumps({"phase9_service_verified": True, "service_restarted": restarted,
                  "preserved_jobs": len(previous), "runtime_hold": after["runtime_hold"]}, indent=2))
' "$mode"
