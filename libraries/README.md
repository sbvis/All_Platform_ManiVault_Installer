# Local dependency storage

This folder is the dedicated home for downloaded and built third-party libraries. Generated contents are ignored by Git; only this guide is tracked.

## Managed locations

- `qt/<version>/<platform>/` contains the selected Qt kit.
- `native/<platform>-<architecture>/installed/` contains vcpkg-managed packages and their installed headers, binaries, and CMake package files.
- `native/<platform>-<architecture>/binary-cache/` contains reusable package archives for project builds.
- `.tools/vcpkg/` contains the pinned vcpkg checkout. `.vcpkg/` contains dependency manifests, overlay ports/triplets, installed dependency packages, buildtrees, and the dependency binary cache.
- `.downloads/` contains downloaded dependency archives while they are being prepared.

Project source checkouts belong in the repository's `sources/` directory, compiler/build trees and installer staging belong in `builds/`, and completed installers belong in `application/`. Qt download archives are kept in `.downloads/qt/`. The application resolves these paths from the checkout root so they do not spill into arbitrary working directories.

## Windows Qt WebEngine path limit

The upstream Qt WebEngine vcpkg port rejects build-tree paths longer than 22 characters. Windows therefore uses a short, hidden cache namespace at the drive root (`<drive>:\.mv\bXX`) for the isolated WebEngine working directory. This is only an intermediate build tree; final installed libraries and reusable package archives still live in `libraries/native/...`. The application creates the short path automatically and does not relocate or delete existing user folders.

Removing generated dependency contents forces downloads or rebuilds on later runs. Use the application's dependency removal controls when removing a registered dependency so the registry and its files stay synchronized.
