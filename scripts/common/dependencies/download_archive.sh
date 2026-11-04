#!/bin/bash
# Download to a temporary file and publish only a readable archive.
download_archive() {
    local archive="$1" url="$2" temporary
    temporary="${archive}.part.$$"
    if ! curl --fail --location --retry 5 --retry-delay 2 --connect-timeout 30 \
        --speed-limit 1024 --speed-time 120 --output "$temporary" "$url"; then
        rm -f "$temporary"
        echo "Download failed: $url. Check network/proxy access and retry." >&2
        return 1
    fi
    case "$archive" in
        *.zip) if ! unzip -tq "$temporary" >/dev/null 2>&1; then
            rm -f "$temporary"; echo "Invalid ZIP download: $url" >&2; return 1
        fi ;;
        *) if ! tar -tf "$temporary" >/dev/null 2>&1; then
            rm -f "$temporary"; echo "Invalid source archive: $url" >&2; return 1
        fi ;;
    esac
    mv -f "$temporary" "$archive"
}
