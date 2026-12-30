"""Verify a temporary service before and after a real Sprite service restart."""

import argparse
import json
import os
import stat
import time
from pathlib import Path

from personal_agent.api import request
from personal_agent.config import Config
from personal_agent.models import ControlError


def wait_for_health(config: Config, previous_instance: str | None) -> dict:
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        try:
            result = request(config.socket_path, {"op": "health"}, timeout=1)
            if result["ready"] and result["instance_id"] != previous_instance:
                return result
        except ControlError as exc:
            if exc.code != "service_unavailable":
                raise
        time.sleep(0.25)
    raise SystemExit("The expected service instance did not become ready")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("step", choices=("before", "after"))
    args = parser.parse_args()
    os.umask(0o077)
    config = Config.load(args.config)
    evidence_file = config.state_dir / "smoke-state.json"
    previous = json.loads(evidence_file.read_text(encoding="utf-8")) if args.step == "after" else None
    health = wait_for_health(config, previous["instance_id"] if previous else None)
    require(health["runtime"] == {"name": "fake", "available": True}, "Expected the fake runtime")
    socket_info = config.socket_path.stat()
    require(
        stat.S_ISSOCK(socket_info.st_mode) and stat.S_IMODE(socket_info.st_mode) == 0o600
        and socket_info.st_uid == os.geteuid(),
        "The control socket is not private to the integration test user",
    )

    submission = {
        "op": "delegate", "repository": args.repo, "issues": [1, 2],
        "constraints": "Phase 1 persistence check", "idempotency_key": "sprite-phase1-smoke",
    }
    if previous is None:
        result = request(config.socket_path, submission)
        delegation = result["delegation"]
        require(result["created"] and delegation["status"] == "queued", "Expected a new queued delegation")
        require([job["issue_number"] for job in delegation["jobs"]] == [1, 2], "Expected two ordered jobs")
        require(all(job["status"] == "queued" for job in delegation["jobs"]), "Expected both jobs to be queued")
        evidence_file.write_text(json.dumps({"instance_id": health["instance_id"], "delegation": delegation}), encoding="utf-8")
    else:
        delegation = request(config.socket_path, {"op": "status", "delegation_id": previous["delegation"]["id"]})
        require(delegation == previous["delegation"], "Delegation or its jobs changed across the restart")

    replay = request(config.socket_path, submission)
    require(replay == {"created": False, "delegation": delegation}, "The repeated request did not deduplicate")
    print(json.dumps({
        "step": args.step, "health": health, "delegation": delegation, "idempotent_replay": True,
    }, indent=2))


if __name__ == "__main__":
    main()
