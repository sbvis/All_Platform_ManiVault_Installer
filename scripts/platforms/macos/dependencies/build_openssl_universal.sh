#!/bin/bash
# Public, checksum-pinned OpenSSL SDK for both supported Mac architectures.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_ROOT="$SCRIPT_DIR"
while [ ! -f "$WORKSPACE_ROOT/.manivault-root" ]; do
    [ "$WORKSPACE_ROOT" != / ] || { echo "Workspace root not found" >&2; exit 1; }
    WORKSPACE_ROOT="$(dirname "$WORKSPACE_ROOT")"
done
LIBRARIES_ROOT="${LIBRARIES_ROOT:-$WORKSPACE_ROOT/libraries}"
source "$WORKSPACE_ROOT/scripts/common/dependencies/download_archive.sh"
VERSION="${OPENSSL_VERSION:-3.6.5}"
[ "$VERSION" = 3.6.5 ] || { echo "OpenSSL $VERSION requires a reviewed archive checksum." >&2; exit 1; }
EXPECTED=40f0b346a9a5cf4cb37f1ecebdc74750c39a95783710061bfac58964883b0831543ecee0aee9f747ea093781b13c58a543b0b935d222519e3cb19648d77a0276
ROOT="$LIBRARIES_ROOT/openssl-$VERSION"
mkdir -p "$ROOT"
ARCHIVE="$ROOT/source.tar.gz"
if [ ! -f "$ARCHIVE" ] || [ "$(shasum -a 512 "$ARCHIVE" | awk '{print $1}')" != "$EXPECTED" ]; then
    download_archive "$ARCHIVE" "https://github.com/openssl/openssl/archive/openssl-$VERSION.tar.gz"
fi
[ "$(shasum -a 512 "$ARCHIVE" | awk '{print $1}')" = "$EXPECTED" ] || { echo "OpenSSL archive checksum mismatch; refusing to build." >&2; exit 1; }
SOURCE="$ROOT/source"
rm -rf "$SOURCE"
mkdir -p "$SOURCE"
tar -xf "$ARCHIVE" -C "$SOURCE" --strip-components=1
for ARCH in x86_64 arm64; do
    BUILD="$ROOT/build_$ARCH"
    PREFIX="$ROOT/install_$ARCH"
    rm -rf "$BUILD" "$PREFIX"
    mkdir -p "$BUILD"
    if [ "$ARCH" = x86_64 ]; then TARGET=darwin64-x86_64-cc; else TARGET=darwin64-arm64-cc; fi
    (
        cd "$BUILD"
        MACOSX_DEPLOYMENT_TARGET="${MIN_MACOS_VERSION:-12.0}" perl "$SOURCE/Configure" "$TARGET" no-shared no-tests no-docs no-engine no-module --openssldir=/etc/ssl --prefix="$PREFIX" --libdir=lib "-mmacosx-version-min=${MIN_MACOS_VERSION:-12.0}"
        make -j"${BUILD_JOBS:-4}"
        make install_sw
    )
done
PREFIX="$ROOT/build_universal"
rm -rf "$PREFIX"
mkdir -p "$PREFIX/lib" "$PREFIX/include"
cp -R "$ROOT/install_arm64/include/openssl" "$PREFIX/include/"
# OpenSSL's generated configuration can vary by architecture.
cp "$ROOT/install_arm64/include/openssl/configuration.h" "$PREFIX/include/openssl/configuration-arm64.h"
cp "$ROOT/install_x86_64/include/openssl/configuration.h" "$PREFIX/include/openssl/configuration-x86_64.h"
cat > "$PREFIX/include/openssl/configuration.h" <<'HEADER'
#if defined(__aarch64__) || defined(__arm64__)
#include "configuration-arm64.h"
#elif defined(__x86_64__)
#include "configuration-x86_64.h"
#else
#error Unsupported OpenSSL architecture
#endif
HEADER
for LIB in libcrypto.a libssl.a; do
    lipo -create "$ROOT/install_x86_64/lib/$LIB" "$ROOT/install_arm64/lib/$LIB" -output "$PREFIX/lib/$LIB"
    for ARCH in x86_64 arm64; do lipo "$PREFIX/lib/$LIB" -verify_arch "$ARCH"; done
done
cp "$SOURCE/LICENSE.txt" "$PREFIX/LICENSE.txt"
echo "OpenSSL $VERSION universal static SDK ready."
