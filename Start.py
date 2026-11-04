#!/usr/bin/env python3
"""Start ManiVault Studio on the current operating system."""
from installer_runtime.bootstrap import main

if __name__ == '__main__':
    import subprocess
    import sys
    try:
        raise SystemExit(main())
    except (OSError, subprocess.CalledProcessError) as exc:
        print('Setup could not finish. Check Python and network access, then retry.\n' + str(exc), file=sys.stderr)
        raise SystemExit(1)
