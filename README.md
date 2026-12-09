# ManiVault Installer

One interface for preparing dependencies, building configured ManiVault projects, and creating an installer for the computer running it.

![ManiVault Installer dashboard in light mode](docs/images/installer-dashboard-light.png#gh-light-mode-only)
![ManiVault Installer dashboard in dark mode](docs/images/installer-dashboard-dark.png#gh-dark-mode-only)

| Platform | Launcher | Installer output |
| --- | --- | --- |
| macOS | `Start.command` | Universal Intel + Apple Silicon DMG |
| Windows | `Start.cmd` | One setup EXE with selected x64 and ARM64 payloads |
| Linux | `Start.sh` | Architecture-specific x64 or ARM64 AppImage |

The host operating system is detected automatically. This creates native installers; it does not build a Windows installer on a Mac or a Mac installer on Linux. Windows creates one setup EXE containing the selected x64/ARM64 payloads. Linux uses standard AppImages, which are architecture-specific. The current Qt/WebEngine desktop stack does not support 32-bit Windows/Linux builds. Windows support starts at Windows 10 version 1809. Linux x64 defaults to Ubuntu 22.04 and ARM64 to Ubuntu 24.04 as their compatibility baselines; both can be selected in the project profile.

## Start

First install Git and Python 3.10 or newer, then clone the repository. Use the launcher shown for your operating system; it creates an isolated `.venv` and installs the Python requirements. Do not copy that environment between computers.

```sh
git clone https://github.com/sbvis/All_Platform_ManiVault_Installer.git
cd All_Platform_ManiVault_Installer
```

### Windows

Install Visual Studio Build Tools with **Desktop development with C++**, plus CMake, Ninja, and NSIS. Open the checkout in PowerShell or Explorer and run:

```powershell
.\Start.cmd
```

The build backend discovers Visual Studio and builds the selected x64 and ARM64 payloads into one setup EXE. Install the Visual Studio C++ toolsets for the selected architectures. Windows 10 version 1809 and Windows 11 are supported Qt 6.10 targets. Windows 32-bit is not supported by the pinned Qt/WebEngine stack.

### macOS

Install Apple's command-line developer tools and the native build utilities:

```sh
xcode-select --install
brew install python git cmake ninja pkg-config
```

Then launch the app from the checkout:

```sh
bash Start.command
```

macOS produces a universal Intel and Apple Silicon DMG. For projects that build HDILib/Vulkan, install the configured Vulkan SDK version and set `VULKAN_SDK` to its `macOS` directory if it is outside the default `~/VulkanSDK/<version>/macOS` location.

### Linux

Build Linux x64 release packages on Ubuntu 22.04 and ARM64 packages on Ubuntu 24.04 to keep each glibc baseline compatible with newer distributions. Install the compiler, Python environment, Qt build, and Vulkan development prerequisites:

```sh
sudo apt-get update
sudo apt-get install build-essential cmake ninja-build git pkg-config curl zip unzip autoconf automake libtool bison flex gperf python3 python3-venv python3-tk libgl1-mesa-dev libxkbcommon-dev libxkbcommon-x11-dev libx11-xcb-dev libxcb-cursor-dev libxrandr-dev libxinerama-dev libxcursor-dev libxi-dev libdbus-1-dev libudev-dev libnss3-dev libvulkan-dev
```

Launch from the checkout with:

```sh
sh Start.sh
```

Linux creates an architecture-specific AppImage for the native x64 or ARM64 host. The default x64 baseline is Ubuntu 22.04/glibc 2.35; the default ARM64 baseline is Ubuntu 24.04/glibc 2.39. Qt 6.10 requires glibc 2.34 or newer. Older Linux distributions and 32-bit systems are outside the supported baseline.

On all three systems the launcher starts the local web interface in your browser. To launch without opening a browser, add `--no-browser`; `--listen-port 58000` selects a port. A terminal launch with `python Start.py` also works when that Python is version 3.10 or newer.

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
2. Run **Check setup**, clone missing repositories, and prepare dependencies. Allow extra time and disk space on the first Windows or Linux build: Qt WebEngine and its prerequisites are compiled for the host.
3. Choose **Create installer**, confirm the release version, and select **Build project and package** or **Use existing build**.
4. Find the resulting installer in **Installers**. **Activity** contains run summaries and full logs. If a stage fails, open its full log, fix the first reported missing prerequisite, then retry; successful dependencies and package caches are kept for the next run.

The same actions work on all three operating systems. Folder browsing, opening folders, process discovery, pause/resume/stop, and copied terminal commands use the host's conventions. Mac-only configuration fields are hidden on other hosts.

## Dependencies

`installer_database/dependencies.json` remains authoritative for versions and prerequisites. Preparation resolves the entire prerequisite chain before building the selected library. Missing registrations and cycles fail with an explicit error. Previously prepared packages are retained when another library is selected.

- **macOS:** custom vcpkg ports wrap the existing universal recipes. The pinned prebuilt Qt kit and established Mac build and DMG pipeline are retained.
- **Windows/Linux:** pinned vcpkg manifests use native ports, with custom ports where necessary to preserve the requested source or patch. Qt is built for the native toolchain; its first build can be substantial. Release dependencies are built once per configuration and reused from binary caches.
- **Qt modules:** Qt is a registered library in the shared dependency list. Its defaults cover only the requested Base, Declarative, Core5Compat, Multimedia, Positioning, SerialPort, SVG, Tools, WebChannel, and WebEngine modules. Required Qt build helpers are resolved as transitive build dependencies. Add a Qt module only when needed in its library settings, or through `QT_EXTRA_MODULES` using space- or comma-separated vcpkg module names (for example `qtcharts`). The same defaults and option apply on macOS, Windows, and Linux.
- **System installs:** Open a library's settings, enable **Prefer a compatible system install**, and choose its install prefix. Add or remove required components with the component chips; Qt starts with its registered component set, and other libraries can define their own checks. The installer checks the version, configured components, and target architecture; if the mapping is incomplete or incompatible, it reports why and uses the managed build. Turning off the preference keeps the managed version available from cache.
- **Build speed:** **Build options → Parallel jobs** offers Auto or 1–32 workers. Auto accounts for available memory and CPU limits. vcpkg divides the total budget between independent packages and compiler workers to avoid multiplying parallelism accidentally, and macOS sends independent registered libraries through one dependency graph so vcpkg can schedule them together. CMake builds use Ninja on Windows, macOS, and Linux; upstream Makefile/Autotools recipes keep their required native build tools and still use parallel jobs.
- **Version switching:** Qt's registered version is shared across profiles. Changing it updates affected project requirements and default Qt folders; previous version folders remain cached.
- **HDILib:** remains outside vcpkg as a directly built dependency. Its prerequisites, including the patched Kompute port, are prepared first.
- **Source pins:** remain separately registered, version-checked, and patched before project configuration.

Native triplets preserve static/shared linkage choices. OpenMP comes from the native compiler; Windows printing uses Qt's native support instead of POSIX CUPS. Version edits invalidate affected dependency identities rather than treating an old output folder as ready.

**Uninstall** retains registration and project requirements. Mac outputs use recovery storage; native packages can be restored from vcpkg's binary cache. Removing a prerequisite presents its installed dependents in removal order and requires confirmation. `if-missing`, `always`, and `skip` modes are supported; skip mode checks readiness before proceeding.

See [projects and dependencies](docs/projects-and-dependencies.md) and [platform setup](docs/platforms.md).

## Portable configuration

Excel is not used. Shared JSON files under `installer_database/` store projects, repositories, library recipes, source pins, project requirements, and installer assets. Checked-in paths are relative to the checkout. External Vulkan SDK locations are discovered from `VULKAN_SDK`; personal SDK paths are not saved into shared configuration.

`.manivault-root` identifies the checkout even after moving or copying it. Keep that marker with the source files. Runtime commands resolve local absolute paths when executed; these generated values are not shared configuration.

Machine settings, history, and full output live in ignored `installer_database/local/`. Server state and temporary run data live in ignored `.installer_runtime/`. Configuration writes use locking, crash recovery, and stale-write detection on all three platforms.

## Removing an installed application

Application packages use each platform's standard removal flow and remove application files while preserving user settings and data. On Windows, run **Uninstall** from the Start menu or Installed apps; if the application is open, the uninstaller asks to close it before deleting locked files. On macOS, quit the application, move its `.app` bundle from Applications to Trash, then eject the disk image. On Linux, quit the application and delete its single `.AppImage` file. These macOS and Linux formats do not install a separate uninstall program or scatter application files across the system.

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

CI runs Ruff on Python and ShellCheck on tracked shell scripts. To run the same checks locally, install Ruff with `python -m pip install ruff==0.17.6` and install ShellCheck with your platform package manager, then run:

```sh
ruff check .
git ls-files -z -- '*.sh' | xargs -0 shellcheck --severity=error
```

## License

The source code in this repository is licensed under the GNU Lesser General Public License v3.0; see [LICENSE](LICENSE). Third-party dependencies, project artwork, and other materials may carry separate terms. Their notices are included with the relevant project materials under `installer_materials/projects/*/license/`.

Run `python -m unittest discover -s .tests` for unit and fixture integration checks. CI runs them on macOS, Windows, and Ubuntu, including a real small CMake build. The native validation workflow prepares the pinned dependency graph on all three systems for dependency-affecting changes and weekly, compiling uncached packages on their native host and reusing ABI-checked package caches when available. Its manual release run builds and packages the selected project on each native host.

Native release validation must pass on its actual host before distributing installers. The presence of a platform adapter or a simulated packaging test alone is not release certification. See [testing and coverage](docs/testing.md).
