#!/usr/bin/env bash
set -euo pipefail
project=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PYTHONPATH="$project/src" exec python3 -B -m personal_agent.sprite_automation "$@"
