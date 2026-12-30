"""Verify a Claude Code clarification and exact worker resume in a temporary workspace."""

import argparse
import json
import tempfile
from pathlib import Path

from .adapters.claude import ClaudeRuntime
from .adapters.codex import RuntimeFailure
from .models import ControlError
from .worker import WORKER_OUTCOME_SCHEMA, validate_outcome


def run_smoke(choice: str) -> dict:
    runtime = ClaudeRuntime()
    with tempfile.TemporaryDirectory(prefix="personal-agent-claude-") as directory:
        root = Path(directory)
        worktree = root / "worker"
        worktree.mkdir()
        schema = root / "outcome.json"
        schema.write_text(json.dumps(WORKER_OUTCOME_SCHEMA), encoding="utf-8")
        first = runtime.start(
            "worker", "After an explicit human choice, write the approved value to style.txt as a plain text line. "
            "The choices are concise and detailed. Before making any changes, return needs_clarification "
            "and ask which style to use. Do not guess. Follow the structured output schema.",
            worktree, sandbox="workspace-write", schema=schema,
        )
        blocker = validate_outcome(first.message)
        if not blocker or set(blocker["options"]) != {"concise", "detailed"} or list(worktree.iterdir()):
            raise RuntimeFailure("clarification_missing", "Claude Code did not pause for the expected choice")
        resumed = runtime.resume(
            first.session_id, f"The developer confirmed {choice}. Apply the original instruction and return completed.",
            worktree, sandbox="workspace-write", schema=schema,
        )
        path = worktree / "style.txt"
        if (validate_outcome(resumed.message) is not None or resumed.session_id != first.session_id
                or list(worktree.iterdir()) != [path] or path.is_symlink() or not path.is_file()
                or path.read_text(encoding="utf-8").strip() != choice):
            raise RuntimeFailure("resume_unverified", "Claude Code did not apply the confirmed choice in the original session")
    return {"claude_smoke_verified": True, "worker_session": first.session_id, "resume_run_id": resumed.run_id,
            "choice": choice}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--choose", required=True, choices=("concise", "detailed"),
                        help="Authorize two Claude Code turns and confirm the fixture's choice")
    args = parser.parse_args()
    try:
        print(json.dumps(run_smoke(args.choose), indent=2))
    except (RuntimeFailure, ControlError, OSError) as exc:
        code = exc.kind if isinstance(exc, RuntimeFailure) else exc.code if isinstance(exc, ControlError) else "workspace_error"
        print(json.dumps({"error": code, "detail": str(exc)}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
