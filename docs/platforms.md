# Platform setup

All hosts need Git, Python 3.10+, CMake, Ninja, sufficient disk space, and a working native C++ compiler. Dependency preparation bootstraps a pinned vcpkg checkout. The first native Qt/WebEngine build uses substantially more time and space than restoring a binary cache.

## macOS

Open `Start.command`. Install Apple's command line tools with `xcode-select --install`. CMake, Ninja, and pkg-config can be installed with Homebrew. Set `VULKAN_SDK` when the SDK is installed outside the usual location for its selected version.

The existing universal Qt kit, dependency recipes, native build stages, and DMG packaging remain in use. Tools such as `lipo`, `macdeployqt`, and `hdiutil` are confined to the Mac backend.

## Windows

Open `Start.cmd` from Explorer or a terminal. Install Visual Studio Build Tools with the **Desktop development with C++** workload, CMake, Ninja, and NSIS. A developer terminal is optional: the backend discovers Visual Studio with `vswhere`, matches its installed version to CMake's generators, and targets the native x64 or ARM64 architecture. An already configured compiler terminal uses Ninja.

Windows uses `Scripts/python.exe`, native file locking, `windeployqt.exe`, and CPack's NSIS generator. Stop commands use `taskkill`, not Unix `kill`. A dedicated real directory at the checkout root shortens deep Qt/Chromium build paths while keeping source and build paths on the same drive; it persists to reuse build files and is ignored by Git. Package and source versions remain pinned; selected static libraries use the dynamic MSVC runtime for compatibility with Qt.

Qt 6.10 supports Windows 10 version 1809 or newer, Windows 11, and Windows on ARM64. The profile selects x64 and/or ARM64 payloads; the packaging step puts them in one NSIS setup EXE and creates a Start menu shortcut for the native architecture. Both payloads are installed when both are selected. Windows 32-bit is not supported by the pinned Qt/WebEngine desktop configuration.

## Linux

Use `sh Start.sh`. Build x64 release AppImages on Ubuntu 22.04 and ARM64 AppImages on Ubuntu 24.04 as the default compatibility baselines. Qt 6.10 requires glibc 2.34 or newer. A typical prerequisite installation is:

```sh
sudo apt-get update
sudo apt-get install build-essential cmake ninja-build git pkg-config curl zip unzip autoconf automake libtool bison flex gperf python3 python3-venv python3-tk libgl1-mesa-dev libxkbcommon-dev libxkbcommon-x11-dev libx11-xcb-dev libxcb-cursor-dev libxrandr-dev libxinerama-dev libxcursor-dev libxi-dev libdbus-1-dev libudev-dev libnss3-dev libvulkan-dev
```

The AppImage includes application/plug-in runtime libraries, Qt platform plug-ins, Qt WebEngine's helper process and resources, and customization files. Core system libraries such as glibc are excluded. The pinned AppImage tool is checksum-verified and extracted for packaging so the build host does not need FUSE. The output uses the host's architecture.

AppImage portability depends on the system libraries used at build time. Ubuntu 22.04/glibc 2.35 is the default x64 baseline and Ubuntu 24.04/glibc 2.39 is the default ARM64 baseline; the project profile can raise either baseline. Building on the selected release baseline supports distributions with that glibc version or newer. Older releases and 32-bit Linux are not supported. ARM64 Linux builds run natively on ARM64 hosts and are separate artifacts from x64. DEB/RPM creation is not implemented by this backend.

## Interface and configuration

The same project and release actions are available on all hosts. Output is automatically listed by the native installer extension. Folder selection can be replaced by typing a path when a graphical picker is unavailable.

Build/install folders are separated by host and architecture. Saved shared paths remain checkout-relative; local output/copy folder preferences are per machine. Legacy JSON column names containing `DMG` are retained for data compatibility, while the interface presents generic installer labels.

## Native validation

`Platform checks` runs unit/integration tests and a native workflow preview on macOS, Windows, and Linux; it also checks that the active Apple compiler and SDK can compile and link C and C++ on macOS. `Native release validation` compiles the pinned dependencies on Windows x64/ARM64, macOS, Linux x64, and Linux ARM64, reusing vcpkg binary packages only when their ABI matches. A manual run builds and packages the selected project on Windows, macOS, and Linux. Private source repositories require suitable Git credentials on those runners.

Project settings expose architecture and minimum-OS choices for macOS, Windows, and Linux in the same editor. macOS keeps its existing universal build settings. Windows offers x64/ARM64 payloads and Windows 10 1809 or Windows 11 22H2 as the minimum; its CMake target version follows that selection, and packaging combines selected payloads into one setup EXE. Linux offers x64/ARM64 targets with independent Ubuntu 22.04/glibc 2.35 or Ubuntu 24.04/glibc 2.39 baselines; building on a newer glibc than the selected baseline is rejected. Linux output remains a standard architecture-specific AppImage, and the pinned Qt/WebEngine build does not support 32-bit desktop targets. On Windows and Linux, external libraries are prepared in Release mode regardless of the selected project build type; the core and plugins continue to use the selected Release, RelWithDebInfo, or Debug configuration. The project card shows the saved choices for the active host platform. Qt-folder and Vulkan SDK settings remain Mac-specific. Folder actions use the host's file manager.
