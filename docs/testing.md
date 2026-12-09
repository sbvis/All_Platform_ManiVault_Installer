# Testing and release validation

Run:

```sh
python -m unittest discover -s .tests
python -m compileall -q installer_runtime scripts
```

## Automated coverage

- Launcher version checks, isolated environments, installation failure, and argument forwarding.
- Host/architecture detection, Windows terminal commands, Visual Studio discovery, and native installer selection.
- Relative workspace paths, spaces in paths, clean-build boundaries, and source/build/install ordering.
- Dependency closure, cycles, missing registrations, exact version pins, retained packages, package receipts, and static/shared linkage selection.
- Lock exclusion, interrupted-run recording, stale process protection, and bounded summaries/full logs.
- Download retries, invalid archives, checksum validation, cached outputs, and previous-version preservation.
- Windows NSIS configuration and Linux AppDir/WebEngine resource assembly using fixtures.
- Atomic installer publishing: failed packaging cannot replace a previous release.
- A real small CMake configure/build/install/run fixture on available native compilers.
- Existing Mac-specific dependency and workflow regression cases on Unix test hosts.

Fixtures verify orchestration and packaging inputs; they are not a substitute for compiling all real projects and launching their installed applications. Mac-only shell/signal fixtures are skipped on Windows, where native adapter tests apply instead.

## CI

`.github/workflows/tests.yml` runs on macOS, Windows, and Ubuntu 22.04/24.04. Linux release packaging runs on native Ubuntu 22.04 x64 and Ubuntu 24.04 ARM64 hosts, matching the default architecture-specific glibc baselines. Native package resolution runs on its own host rather than pretending the Mac is a Windows/Linux compiler.

`.github/workflows/native-release.yml` prepares the selected pinned dependency graph on the actual host for dependency-affecting pull requests, pushes to `master`, and weekly scheduled runs. It compiles packages that are not available in the ABI-checked binary cache. The manual release run prepares dependencies, checks setup, compiles the configured repositories, and packages a Windows setup EXE, macOS DMG, and Linux AppImage. Successful installers and failure logs are retained as artifacts. ABI-matched binary caches reduce subsequent run times.

Before distribution, validate the full project on each actual host, install or extract the resulting artifact on a clean machine, launch the application, and exercise its configured plug-ins and WebEngine content. Signing/notarization and older OS compatibility are separate release checks.

The source privacy/portability audit also runs in CI. Run `python scripts/common/repository/audit.py` before publishing a source copy. The Activity browser checks cover whole-row selection, Shift ranges, stable scrolling and DOM nodes across polling, and the absence of pagination.
