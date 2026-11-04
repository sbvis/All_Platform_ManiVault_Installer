#!/bin/bash
# The only entrypoint that establishes shared dependency build settings.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
while [ ! -f "$WORKSPACE_ROOT/.manivault-root" ]; do
    [ "$WORKSPACE_ROOT" != / ] || { echo "Workspace root not found" >&2; exit 1; }
    WORKSPACE_ROOT="$(dirname "$WORKSPACE_ROOT")"
done
SCRIPTS_ROOT="$WORKSPACE_ROOT/scripts"
source "$SCRIPTS_ROOT/platforms/macos/config/dependency_build.sh"
python3 "$SCRIPT_DIR/dependency_manager.py" "$@"
python3 "$SCRIPT_DIR/fetchcontent_overrides.py" "$LIBRARIES_ROOT" --prepare-only
