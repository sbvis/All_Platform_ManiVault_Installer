#!/usr/bin/env bash
set -euo pipefail

WORKSPACE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
LIBRARIES_ROOT="${LIBRARIES_ROOT:-$WORKSPACE_ROOT/libraries}"
VERSION="${DEPENDENCY_VERSION:-${VULKAN_SDK_VERSION:-1.4.350.0}}"
SDK_ROOT="$LIBRARIES_ROOT/vulkan/$VERSION"
SDK_DIR="$SDK_ROOT/macOS"
ARCHIVE="$LIBRARIES_ROOT/.downloads/vulkansdk-macos-$VERSION.zip"
TEMP_ROOT="$LIBRARIES_ROOT/.tmp"

EXPECTED_SHA256="$(python3 -c 'import json,os; print(json.loads(os.environ["DEPENDENCY_RECIPE_JSON"]).get("archive_sha256", ""))')"
if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ || ! "$EXPECTED_SHA256" =~ ^[a-fA-F0-9]{64}$ ]]; then
  echo "A valid version and pinned archive SHA-256 are required for the Vulkan SDK." >&2
  exit 2
fi

validate_sdk() {
  # LunarG's macOS SDK ships the standard macOS/{bin,include,lib} system
  # tree; it does not ship a VulkanConfig.cmake package. CMake's built-in
  # FindVulkan module locates this tree from VULKAN_SDK.
  [[ -x "$SDK_DIR/bin/glslc" && -f "$SDK_DIR/include/vulkan/vulkan.h" ]]
}

if [[ "${DEPENDENCY_BUILD_MODE:-if-missing}" == "if-missing" ]] && validate_sdk; then
  echo "Vulkan SDK $VERSION is already ready at $SDK_DIR"
  exit 0
fi

mkdir -p "$(dirname "$ARCHIVE")" "$TEMP_ROOT" "$SDK_ROOT"
if [[ ! -f "$ARCHIVE" ]]; then
  # LunarG's SDK is a prebuilt archive, but a stalled mirror must not leave
  # the dependency stage waiting indefinitely. Resume partial downloads while
  # bounding connection, low-speed, and per-attempt total time.
  curl --fail --location --retry 5 --retry-all-errors --retry-delay 2 \
    --connect-timeout 30 --speed-limit 1024 --speed-time 120 --max-time 1800 \
    --continue-at - \
    "https://sdk.lunarg.com/sdk/download/$VERSION/mac/vulkansdk-macos-$VERSION.zip" \
    --output "$ARCHIVE"
fi
actual_sha256="$(shasum -a 256 "$ARCHIVE" | awk '{print $1}')"
if [[ "$actual_sha256" != "$EXPECTED_SHA256" ]]; then
  rm -f "$ARCHIVE"
  echo "Vulkan SDK archive checksum mismatch for $VERSION (expected $EXPECTED_SHA256, got $actual_sha256). The cached archive was removed; retry to download it again." >&2
  exit 1
fi

extract_dir="$(mktemp -d "$TEMP_ROOT/vulkan-sdk-$VERSION.XXXXXX")"
cleanup() { rm -rf "$extract_dir"; }
trap cleanup EXIT
ditto -x -k "$ARCHIVE" "$extract_dir"
installer="$extract_dir/vulkansdk-macos-$VERSION.app/Contents/MacOS/vulkansdk-macOS-$VERSION"
if [[ ! -x "$installer" ]]; then
  echo "The verified Vulkan SDK archive is missing its expected installer: $installer" >&2
  exit 1
fi

# copy_only keeps installation entirely inside this checkout, without sudo,
# writing to /usr/local, or changing the machine's global Vulkan setup.
"$installer" --root "$SDK_ROOT" --accept-licenses --default-answer --confirm-command \
  install com.lunarg.vulkan.core copy_only=1
if ! validate_sdk; then
  echo "Vulkan SDK $VERSION installation completed without glslc and Vulkan headers under $SDK_DIR." >&2
  exit 1
fi
echo "Vulkan SDK $VERSION is ready at $SDK_DIR"
