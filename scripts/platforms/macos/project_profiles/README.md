# Project profiles

Legacy `.env` profiles support direct shell entrypoints. The app's authoritative
project configuration is `installer_database/projects.json`, with repositories
and assets in their separate JSON files. Create or duplicate projects through
the app; refreshes do not import or delete projects based on this directory.
The workflow engine generates per-run profile settings from JSON configuration.

Each profile needs a unique `PROFILE_NAME`, `APP_VERSION`, and `CORE_BRANCH`.
Keep the version semantic (for example `1.5.1`). Repository groups are read from
`DATAPLUGIN_REPOS` and `PLUGIN_REPOS` when present. Copy an existing profile as
a starting point so architecture, minimum macOS version, toolkit versions, and
installer material paths are explicit. For direct shell entrypoints, save the profile as `<profile-id>.env` here.

After creating `manivault-installer.env`, for example:

```sh
./scripts/platforms/macos/entrypoints/build_project.sh manivault-installer
./scripts/platforms/macos/entrypoints/create_installer.sh manivault-installer
DRY_RUN=true ./scripts/platforms/macos/entrypoints/build_project.sh manivault-installer --skip-update --skip-clean
```

Profiles define the product version, core ref, build architectures, and
repository groups. Keep importer repositories in `DATAPLUGIN_REPOS`; put other
plugins in `PLUGIN_REPOS`. Both values are JSON objects with a shared
`defaultBranch` and optional per-repository `branchOverrides`. Pin a release to
a branch or tag. A missing pin is an error; the updater will not silently
switch to a repository's default branch.

`APP_VERSION` uses semantic versioning. The package step stamps it into the app
bundle and the DMG filename. `MIN_CORE_VERSION_MAJOR/MINOR/PATCH/SUFFIX` is the
minimum compatible core version and is separate from the app's release version.

Dependency builds are managed by
`installer_database/dependencies.json`.
Profiles may set `DEPENDENCIES` to select a smaller set; prerequisite entries
are included automatically. See the repository's
[project and release guide](../../../../docs/projects-and-dependencies.md) for adding
profiles, repositories, and native dependencies.
