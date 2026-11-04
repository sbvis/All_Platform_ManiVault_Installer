# Dependency storage

This directory holds generated dependency sources, build outputs, Qt kits, and vcpkg packages. Only this README belongs in Git; source archives and caches are downloaded as needed.

The catalog is `../installer_database/dependencies.json`. The dependency manager preserves each library's existing application-facing install folder while delegating package preparation to custom vcpkg ports. HDILib remains a direct build. Source-only pins remain managed separately.

The pinned vcpkg checkout is in `.tools/vcpkg/`. Generated ports, the local package manifest, installed packages, binary cache, and previous published output folders are under `.vcpkg/`. Set `VCPKG_BINARY_SOURCES` to use an external cache. Native recipes remain universal regardless of the host triplet.

Deleting package caches makes future preparations rebuild or redownload packages. Use the application's uninstall action to remove an installed library with recovery information.
