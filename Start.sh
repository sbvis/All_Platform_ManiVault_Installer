#!/bin/sh
set -eu
ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if [ "$(uname -s)" = Darwin ]; then
    . "$ROOT/scripts/platforms/macos/launcher_environment.sh"
fi
if [ -n "${PYTHON:-}" ]; then
    if ! "$PYTHON" -c 'import sys; raise SystemExit(sys.version_info < (3,10))' >/dev/null 2>&1; then
        echo 'Python 3.10 or newer was not found.' >&2
        echo 'Install Python 3.10 or newer and make it available on PATH, or set PYTHON to its executable.' >&2
        echo 'Then run the ManiVault Studio launcher again.' >&2
        exit 1
    fi
    exec "$PYTHON" "$ROOT/Start.py" "$@"
fi
for candidate in "$ROOT/.venv/bin/python" python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; raise SystemExit(sys.version_info < (3,10))' >/dev/null 2>&1; then
        exec "$candidate" "$ROOT/Start.py" "$@"
    fi
done
echo 'Python 3.10 or newer was not found.' >&2
echo 'Install Python 3.10 or newer and make it available on PATH.' >&2
echo 'Then run the ManiVault Studio launcher again.' >&2
exit 1
