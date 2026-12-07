#!/bin/bash
set -euo pipefail

# Installs Qt Base and the permitted add-on modules used by these projects.
#
# Excludes GPL-only modules and explicitly excluded modules such as Qt Charts.
# Qt Base already contains Qt Concurrent, Network, SQL, XML, Widgets,
# QML, Quick, Test, PrintSupport, and other essential components.
#
# Qt WebEngine is explicitly required.
#
# IMPORTANT:
# Open-source availability does not automatically establish redistribution
# compliance. Check LGPL and third-party licensing obligations separately.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
while [ ! -f "$WORKSPACE_ROOT/.manivault-root" ]; do
    [ "$WORKSPACE_ROOT" != / ] || { echo "Workspace root not found" >&2; exit 1; }
    WORKSPACE_ROOT="$(dirname "$WORKSPACE_ROOT")"
done
SCRIPTS_ROOT="$WORKSPACE_ROOT/scripts"

DEFAULT_LIBRARIES_ROOT="$SCRIPTS_ROOT/../libraries"

LIBRARIES_ROOT="${LIBRARIES_ROOT:-$DEFAULT_LIBRARIES_ROOT}"
mkdir -p "$LIBRARIES_ROOT"
LIBRARIES_ROOT="$(cd "$LIBRARIES_ROOT" && pwd -P)"

QT_VERSION="${QT_VERSION:-6.10.3}"
QT_ARCH="${QT_ARCH:-clang_64}"

QT_DIR="${QT_DIR:-$LIBRARIES_ROOT/qt/$QT_VERSION/macos}"

DEPENDENCY_BUILD_MODE="${DEPENDENCY_BUILD_MODE:-if-missing}"

MODULES_MARKER="$QT_DIR/.manivault-opensource-modules-$QT_VERSION"
DEFAULT_QT_MODULES="qt5compat qtmultimedia qtpositioning qtserialport qtsvg qttools qtwebchannel qtwebengine"
REQUESTED_QT_MODULES="$DEFAULT_QT_MODULES ${QT_EXTRA_MODULES:-}"
for requested_module in $REQUESTED_QT_MODULES; do
    [[ "$requested_module" =~ ^qt[a-zA-Z0-9]+$ ]] || {
        echo "Invalid additional Qt module name: $requested_module" >&2
        exit 1
    }
done

AQTVENV="$LIBRARIES_ROOT/.tools/aqtinstall"
AQTBIN="$AQTVENV/bin/aqt"
# One Qt download/extraction at a time limits memory pressure on smaller Macs.
export AQT_CONFIG="${AQT_CONFIG:-$SCRIPTS_ROOT/platforms/macos/config/aqt.ini}"

# ---------------------------------------------------------------------------
# Verify the installed Qt kit.
# ---------------------------------------------------------------------------

verify_qt() {
    local root="${1:-$QT_DIR}"
    local missing=0
    local binary
    local arch
    local architectures
    local framework_binary
    local package
    local lipo_tool

    echo "Verifying Qt installation at $root"

    lipo_tool="$(xcrun --find lipo 2>/dev/null || command -v lipo || true)"
    if [ -z "$lipo_tool" ]; then
        echo "Xcode's lipo tool is unavailable; select/install the Xcode command line tools." >&2
        return 1
    fi

    if [ ! -f "$root/lib/cmake/Qt6/Qt6Config.cmake" ]; then
        echo "Qt6 CMake package is missing" >&2
        missing=1
    fi

    if [ ! -x "$root/bin/macdeployqt" ]; then
        echo "macdeployqt is missing" >&2
        missing=1
    fi

    # Essential frameworks, including Qt Concurrent.
    for binary in QtCore QtGui QtWidgets QtConcurrent QtWebEngineCore QtWebEngineWidgets QtSerialPort; do

        framework_binary="$root/lib/$binary.framework/Versions/A/$binary"

        if [ ! -f "$framework_binary" ]; then
            echo "Qt framework binary is missing: $framework_binary" >&2
            missing=1
            continue
        fi

        if ! architectures="$("$lipo_tool" -archs "$framework_binary" 2>/dev/null)"; then
            echo "Unable to inspect Qt $binary architectures" >&2
            echo "  Framework binary: $framework_binary" >&2
            file "$framework_binary" >&2 || true
            "$lipo_tool" -info "$framework_binary" >&2 || true
            missing=1
            continue
        fi

        architectures=" $(printf '%s' "$architectures" | tr '[:space:]' ' ') "
        for arch in x86_64 arm64; do
            case "$architectures" in
                *" $arch "*) ;;
                *)
                echo "Qt $binary is missing the $arch architecture" >&2
                echo "  Framework binary: $framework_binary" >&2
                file "$framework_binary" >&2 || true
                "$lipo_tool" -info "$framework_binary" >&2 || true
                missing=1
                ;;
            esac
        done
    done

    # Verify essential CMake components.
    for package in Qt6Concurrent Qt6WebEngineCore Qt6WebEngineWidgets Qt6SerialPort; do

        if [ ! -f "$root/lib/cmake/$package/${package}Config.cmake" ]; then
            echo "Required Qt component is missing: $package" >&2
            missing=1
        fi

    done

    return "$missing"
}

marker_matches_requested_modules() {
    [ -f "$MODULES_MARKER" ] || return 1
    local requested installed
    requested="$(printf '%s\n' $REQUESTED_QT_MODULES | sort -u)"
    installed="$(sed -n '/^Requested add-on modules:$/,/^$/p' "$MODULES_MARKER" | sed '1d;$d' | sort -u)"
    [ -n "$installed" ] && [ "$installed" = "$requested" ]
}

# ---------------------------------------------------------------------------
# Reuse an existing complete installation when possible.
# ---------------------------------------------------------------------------

if [ "$DEPENDENCY_BUILD_MODE" = "if-missing" ] \
    && marker_matches_requested_modules \
    && verify_qt; then

    echo "Qt $QT_VERSION and its open-source modules are already installed."
    echo "Location: $QT_DIR"
    exit 0
fi

# ---------------------------------------------------------------------------
# Skip mode.
# ---------------------------------------------------------------------------

if [ "$DEPENDENCY_BUILD_MODE" = "skip" ]; then

    if ! marker_matches_requested_modules; then
        echo "Qt $QT_VERSION does not have the requested module set." >&2
        echo "Run Build dependencies first." >&2
        exit 1
    fi

    if verify_qt; then
        echo "Qt $QT_VERSION is ready at $QT_DIR"
        exit 0
    fi

    exit 1
fi

# ---------------------------------------------------------------------------
# Validate the host.
# ---------------------------------------------------------------------------

if [ "$(uname -s)" != "Darwin" ]; then
    echo "This Qt installation script requires macOS." >&2
    exit 1
fi

# vcpkg tracks the existing prebuilt Qt recipe and caches the complete kit.
if [ "${MANIVAULT_VCPKG_RECIPE:-}" != 1 ]; then
    vcpkg_options=()
    if [ "$DEPENDENCY_BUILD_MODE" = always ]; then vcpkg_options+=(--force); fi
    exec python3 "$SCRIPTS_ROOT/common/dependencies/vcpkg_backend.py" --name qt --qt-version "$QT_VERSION" \
        ${vcpkg_options[@]+"${vcpkg_options[@]}"} \
        --manifest "${DEPENDENCY_MANIFEST_FILE:-$SCRIPTS_ROOT/../installer_database/dependencies.json}"
fi

# ---------------------------------------------------------------------------
# Prepare the shared installation directory.
# ---------------------------------------------------------------------------

mkdir -p "$(dirname "$QT_DIR")"
# aqt installs this kit into <output>/<version>/macos.
if [ "$(basename "$QT_DIR")" != macos ] || [ "$(basename "$(dirname "$QT_DIR")")" != "$QT_VERSION" ]; then
    echo "Qt directory must end in $QT_VERSION/macos (aqt installation layout)." >&2
    exit 1
fi

QT_DIR="$(cd "$(dirname "$QT_DIR")" && pwd -P)/$(basename "$QT_DIR")"

# ---------------------------------------------------------------------------
# Prepare the pinned aqtinstall environment.
# ---------------------------------------------------------------------------

if [ ! -x "$AQTVENV/bin/python" ] || ! "$AQTVENV/bin/python" -c "import aqt; from importlib.metadata import version; assert version('aqtinstall') == '3.3.0'" >/dev/null 2>&1; then

    echo "Preparing aqtinstall in $AQTVENV"

    mkdir -p "$(dirname "$AQTVENV")"

    python3 -m venv "$AQTVENV"

    "$AQTVENV/bin/python" -m pip install \
        --disable-pip-version-check --retries 5 --timeout 60 \
        'aqtinstall==3.3.0'

fi

# ---------------------------------------------------------------------------
# Excluded modules.
#
# These include GPL-only modules from the Qt 6.10 licensing documentation,
# as well as modules explicitly excluded from this distribution kit.
#
# GPL modules can be redistributed under GPL, but may require your
# application to comply with GPL. They are intentionally excluded here.
# ---------------------------------------------------------------------------

is_excluded_module() {

    case "$1" in

        # GPL-only Qt modules.
        qtcoap)
            return 0
            ;;
        qtgraphs)
            return 0
            ;;
        qtgrpc)
            return 0
            ;;
        qthttpserver)
            return 0
            ;;
        qtlottie)
            return 0
            ;;
        qtmqtt)
            return 0
            ;;
        qtnetworkauth)
            return 0
            ;;
        qtqmlcompiler)
            return 0
            ;;
        qtquick3d)
            return 0
            ;;
        qtquick3dphysics)
            return 0
            ;;
        qtquicktimeline)
            return 0
            ;;
        qtvirtualkeyboard)
            return 0
            ;;
        qtwaylandcompositor)
            return 0
            ;;

        # Explicitly excluded modules.
        qtcharts)
            return 0
            ;;
        qtdatavis3d)
            return 0
            ;;
        qtpurchasing)
            return 0
            ;;
        qtcanvaspainter)
            return 0
            ;;

        *)
            return 1
            ;;

    esac
}

# ---------------------------------------------------------------------------
# Discover every available Qt add-on for this version and architecture.
# ---------------------------------------------------------------------------

echo "Discovering available Qt $QT_VERSION modules..."

retry() {
    local attempt
    for attempt in 1 2 3; do
        if "$@"; then return 0; fi
        echo "Qt download attempt $attempt failed. Retrying..." >&2
        if [ "$attempt" -lt 3 ]; then sleep "$((attempt * 2))"; fi
    done
    echo "Qt download failed after three attempts. Check network/proxy access to download.qt.io and retry Build dependencies; completed libraries are reused." >&2
    return 1
}
AVAILABLE_MODULES="$(retry "$AQTVENV/bin/python" -m aqt list-qt mac desktop --modules "$QT_VERSION" "$QT_ARCH")"

QT_MODULES=()
EXCLUDED_MODULES=()

while IFS= read -r module; do

    # Ignore anything that isn't a module identifier.
    [[ "$module" =~ ^qt[a-zA-Z0-9]+$ ]] || continue

    if is_excluded_module "$module"; then
        EXCLUDED_MODULES+=("$module")
        continue
    fi

    # Keep downloads focused on modules used by the projects. Extra permitted
    # modules can be requested explicitly without changing this script.
    # Keep macOS aqt modules aligned with the native Windows/Linux Qt ports.
    # Add other aqt module names with QT_EXTRA_MODULES when a project needs them.
    case " $REQUESTED_QT_MODULES " in
        *" $module "*) QT_MODULES+=("$module") ;;
    esac

done < <(
    printf '%s\n' "$AVAILABLE_MODULES" |
        tr '[:space:]' '\n'
)

# ---------------------------------------------------------------------------
# Ensure that WebEngine is available.
# ---------------------------------------------------------------------------

if [[ ! " ${QT_MODULES[*]} " =~ [[:space:]]qtwebengine[[:space:]] ]]; then

    echo "ERROR: Qt WebEngine is not available for Qt $QT_VERSION $QT_ARCH." >&2
    echo "Cannot provision the requested Qt installation." >&2
    exit 1

fi

# ---------------------------------------------------------------------------
# Display the selected modules.
# ---------------------------------------------------------------------------

echo
echo "============================================================"
echo "Qt $QT_VERSION"
echo "Architecture: $QT_ARCH"
echo "Installation: $QT_DIR"
echo "============================================================"

echo
echo "Installing required permitted open-source modules:"

printf '  %s\n' "${QT_MODULES[@]}"

echo
echo "Excluded modules:"

if [ -n "${EXCLUDED_MODULES[*]:-}" ]; then
    printf '  %s\n' "${EXCLUDED_MODULES[@]}"
else
    echo "  None"
fi

echo
echo "============================================================"

# ---------------------------------------------------------------------------
# Install Qt Base and all selected add-on modules.
#
# Qt Concurrent is included in Qt Base.
# Qt WebEngine is explicitly included in QT_MODULES.
# ---------------------------------------------------------------------------

echo
echo "Installing universal Qt $QT_VERSION..."
# Remove the completion marker before changing an existing installation.
rm -f "$MODULES_MARKER"
QT_ARCHIVE_DIR="$LIBRARIES_ROOT/.downloads/qt/$QT_VERSION/$QT_ARCH"
mkdir -p "$QT_ARCHIVE_DIR"

retry "$AQTVENV/bin/python" -m aqt install-qt \
    mac \
    desktop \
    "$QT_VERSION" \
    "$QT_ARCH" \
    --outputdir "$(dirname "$(dirname "$QT_DIR")")" \
    --archive-dest "$QT_ARCHIVE_DIR" \
    --keep \
    --modules "${QT_MODULES[@]}"

# ---------------------------------------------------------------------------
# Verify the installation.
# ---------------------------------------------------------------------------

echo
echo "Verifying Qt installation..."

verify_qt

# ---------------------------------------------------------------------------
# Save installation metadata.
# ---------------------------------------------------------------------------

{
    echo "Qt version: $QT_VERSION"
    echo "Architecture: $QT_ARCH"
    echo "Installation: $QT_DIR"
    echo
    echo "Requested add-on modules:"
    printf '%s\n' $REQUESTED_QT_MODULES | sort -u
    echo
    echo "Installed add-on modules:"
    printf '%s\n' "${QT_MODULES[@]}"
    echo
    echo "Excluded modules:"
    printf '%s\n' ${EXCLUDED_MODULES[@]+"${EXCLUDED_MODULES[@]}"}
} > "$MODULES_MARKER"

# ---------------------------------------------------------------------------
# Complete.
# ---------------------------------------------------------------------------

echo
echo "============================================================"
echo "Qt $QT_VERSION installation completed successfully."
echo "============================================================"

echo "Qt directory: $QT_DIR"
echo "Qt Concurrent: available"
echo "Qt WebEngine: available"
echo "Universal architectures: x86_64, arm64"
echo "Open-source add-on modules: ${#QT_MODULES[@]}"

echo
echo "Ready for project builds."
