#!/bin/bash
WORKSPACE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
while [ ! -f "$WORKSPACE_ROOT/.manivault-root" ]; do
    [ "$WORKSPACE_ROOT" != / ] || { echo "Workspace root not found" >&2; exit 1; }
    WORKSPACE_ROOT="$(dirname "$WORKSPACE_ROOT")"
done
SCRIPTS_ROOT="$WORKSPACE_ROOT/scripts"
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
COMPILER_ONLY=0
if [[ "${1:-}" == "--compiler-only" ]]; then COMPILER_ONLY=1; fi
if [ "$(uname -s)" != Darwin ]; then
    echo "Native installer builds require macOS." >&2
    exit 1
fi
if [[ -z "${DEVELOPER_DIR:-}" ]]; then
    if ! DEVELOPER_DIR="$(xcode-select -p 2>/dev/null)" || [[ -z "$DEVELOPER_DIR" ]]; then
        echo "Apple's active developer directory could not be found. Install or select Xcode Command Line Tools, then run xcode-select --install." >&2
        exit 1
    fi
fi
export DEVELOPER_DIR
if ! xcrun --find clang >/dev/null 2>&1; then
    echo "Apple command line tools are missing. Run xcode-select --install, finish installation, then retry." >&2
    exit 1
fi
if ! APPLE_CC="$(xcrun --find clang 2>/dev/null)" || \
   ! APPLE_CXX="$(xcrun --find clang++ 2>/dev/null)" || \
   ! APPLE_LD="$(xcrun --find ld 2>/dev/null)" || \
   ! APPLE_SDK="$(xcrun --sdk macosx --show-sdk-path 2>/dev/null)" || \
   [[ ! -x "$APPLE_CC" || ! -x "$APPLE_CXX" || ! -x "$APPLE_LD" || ! -d "$APPLE_SDK" ]]; then
    echo "The active Xcode/Command Line Tools installation is incomplete. Select a valid installation with xcode-select, then retry." >&2
    exit 1
fi
export CC="$APPLE_CC" CXX="$APPLE_CXX" LD="$APPLE_LD" SDKROOT="$APPLE_SDK" CMAKE_OSX_SYSROOT="$APPLE_SDK"
unset CFLAGS CXXFLAGS CPPFLAGS LDFLAGS
echo "Apple toolchain: developer=$DEVELOPER_DIR; clang=$APPLE_CC; clang++=$APPLE_CXX; ld=$APPLE_LD; SDK=$APPLE_SDK"
COMPILER_CHECK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/manivault-compiler-check.XXXXXX")"
trap 'rm -rf "$COMPILER_CHECK_DIR"' EXIT
printf 'int main(void) { return 0; }\n' > "$COMPILER_CHECK_DIR/compiler-check.c"
printf 'int main() { return 0; }\n' > "$COMPILER_CHECK_DIR/compiler-check.cpp"
UNIVERSAL_ARCH_FLAGS=(-arch x86_64 -arch arm64 -isysroot "$APPLE_SDK" -mmacosx-version-min=12.0)
if ! "$APPLE_CC" "${UNIVERSAL_ARCH_FLAGS[@]}" "$COMPILER_CHECK_DIR/compiler-check.c" -o "$COMPILER_CHECK_DIR/compiler-check-c" >/dev/null 2>&1; then
    echo "The selected Apple C compiler/linker cannot build the installer’s universal x86_64 + arm64 target with SDK $APPLE_SDK. Select a matching Xcode/Command Line Tools installation with xcode-select, then retry." >&2
    exit 1
fi
if ! "$APPLE_CXX" "${UNIVERSAL_ARCH_FLAGS[@]}" "$COMPILER_CHECK_DIR/compiler-check.cpp" -o "$COMPILER_CHECK_DIR/compiler-check-cxx" >/dev/null 2>&1; then
    echo "The selected Apple C++ compiler/linker cannot build the installer’s universal x86_64 + arm64 target with SDK $APPLE_SDK. Select a matching Xcode/Command Line Tools installation with xcode-select, then retry." >&2
    exit 1
fi
if [[ "$COMPILER_ONLY" == 1 ]]; then
    echo "Apple Clang and the macOS SDK compile and link C and C++ programs successfully."
    exit 0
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
