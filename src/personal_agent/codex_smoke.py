"""Exercise authenticated Codex start and exact resume in a private test workspace."""

import argparse
import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from .adapters.codex import CodexRuntime, RuntimeEvent, RuntimeFailure, TurnResult


DETAIL_SCHEMA = {
    "type": "object",
    "properties": {"detail": {"type": "string"}},
    "required": ["detail"],
    "additionalProperties": False,
}


def verify_detail(turn: TurnResult, expected: str) -> dict:
    try:
        result = json.loads(turn.message)
    except (ValueError, RecursionError) as exc:
        raise RuntimeFailure("invalid_output", "Expected a structured JSON result from Codex",
                             run_id=turn.run_id, session_id=turn.session_id) from exc
    if result != {"detail": expected}:
        raise RuntimeFailure("detail_mismatch", "Codex returned a different detail",
                             run_id=turn.run_id, session_id=turn.session_id)
    return {
        "session_id": turn.session_id, "run_id": turn.run_id, "usage": turn.usage,
        "schema_enforced": turn.schema_enforced, "detail": result["detail"],
    }


def initial_prompt(detail: str) -> str:
    return (
        f"This is a private session continuity test. Remember this exact detail for a later turn: {detail}. "
        'Use no tools. Reply with only one JSON object with the string field "detail" containing that value.'
    )


def run_smoke(root: Path, timeout: float) -> dict:
    runtime = CodexRuntime(timeout=timeout)
    status = runtime.check_available()
    if not status.available:
        raise RuntimeFailure(status.failure or "auth_required", "The saved ChatGPT login is unavailable")
    workspace = root / "probe-workspace"
    workspace.mkdir()
    subprocess.run(["git", "init", "--quiet", str(workspace)], check=True, stdin=subprocess.DEVNULL, timeout=10)
    schema = root / "probe-schema.json"
    schema.write_text(json.dumps(DETAIL_SCHEMA), encoding="utf-8")

    def emit(event: RuntimeEvent) -> None:
        with (root / "probe-events.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(asdict(event)) + "\n")

    manager_detail = f"manager-{uuid4().hex[:12]}"
    worker_detail = f"worker-{uuid4().hex[:12]}"
    manager = runtime.start("manager", initial_prompt(manager_detail), workspace, schema=schema, emit=emit)
    manager_result = verify_detail(manager, manager_detail)
    worker = runtime.start("worker", initial_prompt(worker_detail), workspace, schema=schema, emit=emit)
    worker_result = verify_detail(worker, worker_detail)
    if worker.session_id == manager.session_id:
        raise RuntimeFailure("session_mismatch", "Manager and worker must have distinct sessions")

    resumed = runtime.resume(
        manager.session_id,
        'Recall the exact detail I asked you to remember in this conversation. Use no tools. '
        'Return only a JSON object with the string field "detail" containing that value.',
        workspace, schema=schema, emit=emit,
    )
    return {
        "runtime": asdict(status), "manager": manager_result, "worker": worker_result,
        "resumed_manager": verify_detail(resumed, manager_detail), "exact_session_resume": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Private directory for this single integration run")
    parser.add_argument("--timeout", type=float, default=120, help="Maximum seconds per model turn")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        result = run_smoke(args.root, args.timeout)
    except RuntimeFailure as exc:
        print(json.dumps({"error": exc.kind, "message": str(exc), "run_id": exc.run_id,
                          "session_id": exc.session_id}), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
