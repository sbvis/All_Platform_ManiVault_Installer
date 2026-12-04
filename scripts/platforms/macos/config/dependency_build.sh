#!/bin/bash
WORKSPACE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
while [ ! -f "$WORKSPACE_ROOT/.manivault-root" ]; do
    [ "$WORKSPACE_ROOT" != / ] || { echo "Workspace root not found" >&2; exit 1; }
    WORKSPACE_ROOT="$(dirname "$WORKSPACE_ROOT")"
done
SCRIPTS_ROOT="$WORKSPACE_ROOT/scripts"
# Shared settings for dependency-only builds. These are intentionally separate
# from project build settings because shared libraries are built universally.
: "${DEPENDENCY_BUILD_TYPE:=Release}"
: "${DEPENDENCY_ARCHS:=x86_64;arm64}"
: "${DEPENDENCY_MIN_MACOS_VERSION:=12.0}"
: "${DEPENDENCY_CMAKE_GENERATOR:=Ninja}"
# Dependency builds intentionally use their own settings, even when launched
# from a project profile whose BUILD_TYPE/ARCHS values differ.
BUILD_TYPE="$DEPENDENCY_BUILD_TYPE"
ARCHS="$DEPENDENCY_ARCHS"
MIN_MACOS_VERSION="$DEPENDENCY_MIN_MACOS_VERSION"
: "${LIBRARIES_ROOT:=$SCRIPTS_ROOT/../libraries}"
export DEPENDENCY_BUILD_TYPE DEPENDENCY_ARCHS DEPENDENCY_MIN_MACOS_VERSION DEPENDENCY_CMAKE_GENERATOR
export BUILD_TYPE ARCHS MIN_MACOS_VERSION LIBRARIES_ROOT

# Share the application's CPU/memory-aware default with direct shell launches.
if [ -z "${BUILD_JOBS:-}" ]; then
    BUILD_JOBS="$(PYTHONPATH="$WORKSPACE_ROOT${PYTHONPATH:+:$PYTHONPATH}" python3 -c 'from installer_runtime.common.performance import automatic_jobs; print(automatic_jobs())' 2>/dev/null || echo 2)"
fi
export BUILD_JOBS
export CMAKE_BUILD_PARALLEL_LEVEL="$BUILD_JOBS"
