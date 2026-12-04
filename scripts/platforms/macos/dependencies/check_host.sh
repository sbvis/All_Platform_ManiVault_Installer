#!/bin/bash
WORKSPACE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
while [ ! -f "$WORKSPACE_ROOT/.manivault-root" ]; do
    [ "$WORKSPACE_ROOT" != / ] || { echo "Workspace root not found" >&2; exit 1; }
    WORKSPACE_ROOT="$(dirname "$WORKSPACE_ROOT")"
done
SCRIPTS_ROOT="$WORKSPACE_ROOT/scripts"
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [ "$(uname -s)" != Darwin ]; then
    echo "Native installer builds require macOS." >&2
    exit 1
fi
if ! xcrun --find clang >/dev/null 2>&1; then
    echo "Apple command line tools are missing. Run xcode-select --install, finish installation, then retry." >&2
    exit 1
fi
missing=()
for tool in git cmake ninja pkg-config clang lipo make python3; do
    command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
done
if [ "${#missing[@]}" -gt 0 ]; then
    echo "Missing build tools: ${missing[*]}. Install CMake, Ninja and pkg-config (brew install cmake ninja pkg-config), then retry." >&2
    exit 1
fi
if [ -n "${BUILD_JOBS:-}" ]; then
    jobs="$BUILD_JOBS"
else
    jobs="$(PYTHONPATH="$WORKSPACE_ROOT${PYTHONPATH:+:$PYTHONPATH}" python3 -c 'from installer_runtime.common.performance import automatic_jobs; print(automatic_jobs())' 2>/dev/null || echo 2)"
fi
case "$jobs" in
    1|[2-9]|[1-2][0-9]|3[0-2]) ;;
    *) echo "Build jobs must be an integer from 1 to 32." >&2; exit 1 ;;
esac
root="${LIBRARIES_ROOT:-$WORKSPACE_ROOT/libraries}"
mkdir -p "$root"
free_kb=$(df -Pk "$root" | awk 'NR==2 {print $4}')
if [ "${free_kb:-0}" -lt 5242880 ]; then
    echo "Less than 5 GB of disk space is available for dependency downloads and builds. Free space and retry." >&2
    exit 1
fi
echo "Build tools ready. Parallel jobs: $jobs. Available disk: $((free_kb / 1048576)) GB."
