# ManiVault Installer

One interface for preparing dependencies, building configured ManiVault projects, and creating an installer for the computer running it.

| Platform | Launcher | Installer output |
| --- | --- | --- |
| macOS | `Start.command` | Universal Intel + Apple Silicon DMG |
| Windows | `Start.cmd` | x64 setup EXE |
| Linux | `Start.sh` | AppImage for the host architecture |

The host is detected automatically. This creates native installers; it does not build a Windows installer on a Mac or a Mac installer on Linux. Windows x64 is used because the pinned Qt WebEngine does not support Windows ARM64; Windows 11 ARM64 can use its x64 emulation. Linux release validation targets Ubuntu 24.04.

## Start

Install Python 3.10 or newer and Git, then use the launcher for your platform. The launcher creates an isolated environment and installs the Python requirements. For a terminal launch, `python Start.py` works on every supported host with a compatible Python interpreter.

Native builds need the platform's compiler, CMake, Ninja, and package tools. See the [platform setup guide](docs/platforms.md). The app's **Check setup** reports missing prerequisites. Package dependencies and their prerequisites are prepared automatically; users do not install individual C++ libraries manually.

Launcher flags work across platforms:

```text
--status                 Show the current server address and health
--print-port             Print its port
--listen-port 58000      Select a port
--no-browser             Leave the browser closed
```

When updating an already-running copy, stop the old server using its displayed terminal command and reopen the launcher. Existing verified dependencies and local history are retained.

## Create an installer

1. Select a project in **Build workflow**. **Project & plug-ins** manages its settings and repository pins.
2. Run **Check setup**, clone missing repositories, and prepare dependencies.
3. Choose **Create installer**, confirm the release version, and select **Build project and package** or **Use existing build**.
4. Find the resulting installer in **Installers**. **Activity** contains run summaries and full logs.

The same actions work on all three operating systems. Folder browsing, opening folders, process discovery, pause/resume/stop, and copied terminal commands use the host's conventions. Mac-only configuration fields are hidden on other hosts.

## Dependencies

`installer_database/dependencies.json` remains authoritative for versions and prerequisites. Preparation resolves the entire prerequisite chain before building the selected library. Missing registrations and cycles fail with an explicit error. Previously prepared packages are retained when another library is selected.

- **macOS:** custom vcpkg ports wrap the existing universal recipes. The pinned prebuilt Qt kit and established Mac build and DMG pipeline are retained.
- **Windows/Linux:** pinned vcpkg manifests use native ports, with custom ports where necessary to preserve the requested source or patch. Qt is built for the native toolchain; its first build can be substantial. Release dependencies are built once per configuration and reused from binary caches.
- **HDILib:** remains outside vcpkg as a directly built dependency. Its prerequisites, including the patched Kompute port, are prepared first.
- **Source pins:** remain separately registered, version-checked, and patched before project configuration.

Native triplets preserve static/shared linkage choices. OpenMP comes from the native compiler; Windows printing uses Qt's native support instead of POSIX CUPS. Version edits invalidate affected dependency identities rather than treating an old output folder as ready.

**Uninstall** retains registration and project requirements. Mac outputs use recovery storage; native packages can be restored from vcpkg's binary cache. Removing a prerequisite presents its installed dependents in removal order and requires confirmation. `if-missing`, `always`, and `skip` modes are supported; skip mode checks readiness before proceeding.

See [projects and dependencies](docs/projects-and-dependencies.md) and [platform setup](docs/platforms.md).

## Portable configuration

Excel is not used. Shared JSON files under `installer_database/` store projects, repositories, library recipes, source pins, project requirements, and installer assets. Checked-in paths are relative to the checkout. External Vulkan SDK locations are discovered from `VULKAN_SDK`; personal SDK paths are not saved into shared configuration.

`.manivault-root` identifies the checkout even after moving or copying it. Keep that marker with the source files. Runtime commands resolve local absolute paths when executed; these generated values are not shared configuration.

Machine settings, history, and full output live in ignored `installer_database/local/`. Server state and temporary run data live in ignored `.installer_runtime/`. Configuration writes use locking, crash recovery, and stale-write detection on all three platforms.

Do not copy `.venv` or build directories to another computer. The launcher replaces incompatible copied environments. Use a shared vcpkg binary cache through `VCPKG_BINARY_SOURCES` when appropriate.

## Share, fork, or move this repository

No personal GitHub token or repository-specific secret is required in the tracked source. The workflows follow the current repository automatically. Changing the installer repository's remote does not require editing application code.

Use `python -m scripts.common.repository.export_source` to share source without Git history, `.github`, credentials, or local state. Keep generated data and credentials out of the copy. The [sharing and migration guide](docs/sharing.md) covers a new remote, a fresh repository without old history, application-source changes, credentials, and clean-machine setup. Run `python scripts/common/repository/audit.py` before publishing.

## Command line

Use the same Python environment as the launcher. After opening the app once, macOS/Linux users can activate it with `source .venv/bin/activate`, then use the commands below. On Windows Command Prompt, activate it with `.venv\Scripts\activate.bat`. In PowerShell, call `.\.venv\Scripts\python.exe` in place of `python` to avoid activation-policy changes:

```sh
python scripts/installer_engine.py list
python scripts/installer_engine.py check cytosplore-viewer-2026
python scripts/installer_engine.py clone cytosplore-viewer-2026
python scripts/installer_engine.py dependencies cytosplore-viewer-2026
python scripts/installer_engine.py full cytosplore-viewer-2026 --dry-run
python scripts/installer_engine.py full cytosplore-viewer-2026
```

Dry runs describe the selected host's workflow without downloading, compiling, or packaging. Incremental builds and build-job limits remain available. Inspect the first error in **Full log** when a run fails; a retry reuses verified or cached work.

## Organization and verification

Application code is under `installer_runtime/`, shared build code under `scripts/common/`, and platform implementations under `scripts/platforms/`. The root launchers are entrypoints. See the [folder map](docs/structure.md).

Run `python -m unittest discover -s tests` for unit and fixture integration checks. CI runs them on macOS, Windows, and Ubuntu, including a real small CMake build. The native validation workflow compiles the pinned dependency graph on all three systems for dependency-affecting changes and weekly; its manual release run builds and packages the selected project on each native host.

Native release validation must pass on its actual host before distributing installers. The presence of a platform adapter or a simulated packaging test alone is not release certification. See [testing and coverage](docs/testing.md).
