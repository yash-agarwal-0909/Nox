#!/usr/bin/env bash
set -euo pipefail
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
export PYTHONPATH="$source_dir/src"
exec python3 -m nox.installer --source "$source_dir" "$@"
