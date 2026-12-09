# shellcheck shell=bash
WORKSPACE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
while [ ! -f "$WORKSPACE_ROOT/.manivault-root" ]; do
    [ "$WORKSPACE_ROOT" != / ] || { echo "Workspace root not found" >&2; exit 1; }
    WORKSPACE_ROOT="$(dirname "$WORKSPACE_ROOT")"
done
SCRIPTS_ROOT="$WORKSPACE_ROOT/scripts"
: "${BUILD_TYPE:=Release}"
: "${ARCHS:=x86_64;arm64}"
: "${MIN_MACOS_VERSION:=13.3}"
: "${REPOSITORIES_TO_CLONE:=}"
: "${UPDATE_REPOS_LIST:=}"
: "${SOURCE_ROOT:=}"
: "${BUILD_ROOT:=}"
: "${INSTALL_DIR:=}"
: "${OUTPUT_DIR:=}"
: "${INSTALL_COPY_DIR:=}"
: "${INSTALL_DMG_TEMP_DIR:=}"
: "${APP_NAME:=ManiVault Studio.app}"
: "${CUSTOMIZATION_FOLDER_PRESENT:=true}"
: "${RUN_COMMON_DEPENDENCY_BUILDS:=false}"
: "${DEPENDENCY_BUILD_MODE:=if-missing}"
: "${EXCLUDED_PLUGINS:=}"
: "${APPLY_FOLDER_ICONS:=true}"
