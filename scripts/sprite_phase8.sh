#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 3 ]]; then
    exit 2
fi
organization=$1
sprite=$2
mode=$3
shift 3
case "$mode" in
    --test|--preflight|--dial|--ask-confirmation-preference|--prepare-clarification)
        [[ $# -eq 0 ]] || exit 2 ;;
    --verify-confirmation-audio)
        [[ $# -eq 0 || ( $# -eq 1 && $1 =~ ^[a-z0-9][a-z0-9-]{0,31}$ ) ]] || exit 2 ;;
    --call-clarification)
        [[ ${1:-} =~ ^[0-9a-f]{32}$ && ( $# -eq 1 || ( $# -eq 3 && $2 == --attempt && $3 =~ ^[a-z0-9][a-z0-9-]{0,31}$ ) ) ]] || exit 2 ;;
    --verify-clarification)
        [[ $# -eq 1 && $1 =~ ^[0-9a-f]{32}$ ]] || exit 2 ;;
    --confirm-clarification)
        [[ $# -eq 3 && $1 =~ ^[0-9a-f]{32}$ && -n $2 && $3 == --confirm ]] || exit 2 ;;
    *)
        echo "Expected a Phase 8 test, preflight, dial, or clarification command" >&2
        exit 2 ;;
esac
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
fly_cli=${FLY_CLI:-$(command -v fly || command -v flyctl || printf '%s\n' "$HOME/.fly/bin/fly")}

tar -czf - --exclude=__pycache__ src/personal_agent tests/test_voice_call_smoke.py tests/test_voice_clarification.py | \
    "$fly_cli" sprites exec -o "$organization" -s "$sprite" --no-port-forward --stdin \
    -- python3 -c '
import os
import sys
import tarfile
from pathlib import Path
from uuid import uuid4

os.umask(0o077)
base = Path.home() / ".local/state/personal-agent"
root = base / "phase8" / uuid4().hex
root.mkdir(parents=True)
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz") as bundle:
    bundle.extractall(root, filter="data")
print(f"Deployed Phase 8 to {root}", flush=True)
interpreter = str(base / "phase8-receiver-env" / "bin/python")
environment = os.environ | {"PYTHONPATH": str(root / "src")}
mode = sys.argv[1]
parameters = sys.argv[2:]
if mode == "--test":
    os.chdir(root)
    os.execve(interpreter, [interpreter, "-B", "-m", "unittest", "discover",
                           "-s", "tests", "-p", "test_voice*.py", "-v"], environment)
if mode in ("--prepare-clarification", "--verify-clarification"):
    action = ["--prepare"] if mode == "--prepare-clarification" else ["--verify", parameters[0]]
    os.execve(interpreter, [interpreter, "-B", "-m", "personal_agent.voice_acceptance",
                           "--state", str(base / "phase8"), *action], environment)
if mode in ("--call-clarification", "--confirm-clarification"):
    identifier = parameters[0]
    state = base / "phase8" / "clarification" / identifier
    if mode == "--confirm-clarification":
        args = [interpreter, "-B", "-m", "personal_agent.cli", "voice-confirm", "--receipt",
                str(state / "answer.json"), "--clarification", identifier, "--choice", parameters[1], "--confirm"]
    else:
        state.parent.mkdir(mode=0o700, exist_ok=True)
        args = [interpreter, "-B", "-m", "personal_agent.voice_call_smoke", "--state", str(state),
                "--dial", "--clarification", identifier, *parameters[1:]]
    os.execve(interpreter, args, environment)
state = base / "phase8" / {
    "--ask-confirmation-preference": "confirmation-preference", "--verify-confirmation-audio": "confirmation-audio",
}.get(mode, "sip-test")
if mode == "--verify-confirmation-audio" and parameters:
    state = state.with_name(state.name + "-" + parameters[0])
args = [interpreter, "-B", "-m", "personal_agent.voice_call_smoke", "--state", str(state)]
if sys.argv[1] == "--dial":
    args.append("--dial")
elif mode in ("--ask-confirmation-preference", "--verify-confirmation-audio"):
    args.extend(["--dial", "--ask-confirmation-preference"])
os.execve(interpreter, args, environment)
' "$mode" "$@"
