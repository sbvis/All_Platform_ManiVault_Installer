# Platform setup

All hosts need Git, Python 3.10+, CMake, Ninja, sufficient disk space, and a working native C++ compiler. Dependency preparation bootstraps a pinned vcpkg checkout. The first native Qt/WebEngine build uses substantially more time and space than restoring a binary cache.

## macOS

Open `Start.command`. Install Apple's command line tools with `xcode-select --install`. CMake, Ninja, and pkg-config can be installed with Homebrew. Set `VULKAN_SDK` when the SDK is installed outside the usual location for its selected version.

The existing universal Qt kit, dependency recipes, native build stages, and DMG packaging remain in use. Tools such as `lipo`, `macdeployqt`, and `hdiutil` are confined to the Mac backend.

## Windows

Open `Start.cmd` from Explorer or a terminal. Install Visual Studio Build Tools with the **Desktop development with C++** workload, CMake, Ninja, and NSIS. A developer terminal is optional: the backend discovers Visual Studio with `vswhere`, matches its installed version to CMake's generators, and targets x64. An already configured compiler terminal uses Ninja.

Windows uses `Scripts/python.exe`, native file locking, `windeployqt.exe`, and CPack's NSIS generator. Stop commands use `taskkill`, not Unix `kill`. A dedicated real directory at the checkout root shortens deep Qt/Chromium build paths while keeping source and build paths on the same drive; it persists to reuse build files and is ignored by Git. Package and source versions remain pinned; selected static libraries use the dynamic MSVC runtime for compatibility with Qt.

Windows 11 ARM64 can build/use the x64 application through emulation. Native Windows ARM64 Qt WebEngine is not claimed as supported by this pinned toolchain.

## Linux

Use `sh Start.sh`. Ubuntu 24.04 is the native release-validation baseline. A typical prerequisite installation is:

```sh
sudo apt-get update
sudo apt-get install build-essential cmake ninja-build git pkg-config curl zip unzip autoconf automake libtool bison flex gperf python3 python3-venv python3-tk libgl1-mesa-dev libxkbcommon-dev libxkbcommon-x11-dev libx11-xcb-dev libxcb-cursor-dev libxrandr-dev libxinerama-dev libxcursor-dev libxi-dev libdbus-1-dev libudev-dev libnss3-dev libvulkan-dev
```

The AppImage includes application/plug-in runtime libraries, Qt platform plug-ins, Qt WebEngine's helper process and resources, and customization files. Core system libraries such as glibc are excluded. The pinned AppImage tool is checksum-verified and extracted for packaging so the build host does not need FUSE. The output uses the host's architecture.

AppImage portability still depends on the Linux baseline it was built against; compatibility with older distributions needs separate validation. DEB/RPM creation is not implemented by this backend.

## Interface and configuration

The same project and release actions are available on all hosts. Output is automatically listed by the native installer extension. Folder selection can be replaced by typing a path when a graphical picker is unavailable.

Build/install folders are separated by host and architecture. Saved shared paths remain checkout-relative; local output/copy folder preferences are per machine. Legacy JSON column names containing `DMG` are retained for data compatibility, while the interface presents generic installer labels.

## Native validation

`Platform checks` runs tests on all three hosts. Its Windows/Linux jobs also resolve the complete pinned package graph without compiling it. `Native release validation` prepares dependencies on the native host and reuses vcpkg binary packages only when their ABI matches. Its manual run builds and packages the selected project on Windows, macOS, and Linux. Private source repositories require suitable Git credentials on those runners.

The interface uses the build host, not the browser's operating system, for platform details. Mac profiles show their configured Intel/Apple silicon targets and minimum macOS version. Windows profiles show x64; Linux profiles show the native target architecture. The saved application version is shown on every host. Mac-only architecture, deployment-target, Qt-folder, and Vulkan SDK settings are hidden on other hosts, where vcpkg supplies the native packages. Folder actions use the host's file manager.
