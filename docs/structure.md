# Folder map

```text
Start.command / Start.cmd / Start.sh / Start.py   User-facing launchers
installer_runtime/
  bootstrap.py                                  Shared environment setup
  server.py                                     Shared interface/API server
  common/
    database.py                                 JSON persistence and recovery
    dependency_config.py / dependency_actions.py Version identities and recovery
    project_requirements.py                     Project readiness
    platform.py / locking.py / instances.py      Host operations and process safety
    performance.py / files.py                    Build limits and file operations
ui/                                             Shared interface assets
scripts/
  installer_engine.py                           Stable command-line entrypoint
  common/
    workflow/                                   Clone/build/package orchestration
    dependencies/                               Catalog resolution, caches, recipes, patches
    profiles/                                   Configuration validation and exports
    repository/                                 Source privacy and portability audit
    lib/                                        Source fingerprinting
    native_backend.py                           Windows/Linux CMake orchestration
    downloads.py / packaging.py                 Verified downloads and atomic publishing
    operation_lock.py                           Concurrent operation exclusion
  platforms/
    macos/
      dependencies/                             Universal Mac recipes, including direct HDILib
      stages/                                   Core, data plug-ins, and plug-ins
        plugins/ / diagnostics/                 Specialized stage helpers
      package/                                  DMG, runtime staging, artwork, and signing helpers
        upload/                                 Optional Dropbox handoff
      cmake/                                    Mac-specific package-discovery adapters
      config/ / lib/                            Mac toolchain and build settings
      pipeline/ / entrypoints/ / repos/          Existing shell workflows
      project_profiles/                         Generated legacy shell exports
      debug/                                    Native Mac debug helpers
    windows/
      packaging.py                              NSIS setup configuration
      toolchain.py                              MSVC and NSIS discovery
      workspace.py                              Short Qt/Chromium build paths
    linux/
      packaging.py                              AppDir, Qt deployment, and AppImage tooling
installer_database/
  *.json                                        Shared portable configuration
  defaults/                                     Empty initial history and local settings
  local/                                        Ignored per-machine state and full logs
installer_materials/
  projects/<project>/                           Project-specific customization
    assets/                                     Project splash screens and logos
    license/                                    Project application and third-party licenses
sources/ / builds/ / libraries/                  Ignored generated data
.installer_runtime/                             Ignored server/run state and logs
.tests/                                         Unit and fixture integration checks
.github/workflows/                              Platform checks and native release validation
docs/                                           Setup, project, debugging, and testing guides
```

Paths are resolved using `.manivault-root`. Do not depend on the working directory or a developer's home folder. Add a shared operation under `common`; place code that uses a platform-only tool under its platform directory. Keep generated checkouts, binaries, installers, caches, and logs out of source folders.

The Mac shell entrypoints remain available for existing workflows, but the shared engine chooses the native backend automatically for normal interface and command-line actions.
