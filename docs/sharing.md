# Share or move the installer repository

The installer repository can have a different owner, name, remote, or local folder name. Keep `.manivault-root`, the launchers, shared JSON configuration, scripts, interface, and project materials together.

## Clone on another machine

Replace `YOUR-ORG/YOUR-INSTALLER` with the destination repository, then clone normally:

```sh
git clone https://github.com/YOUR-ORG/YOUR-INSTALLER.git installer
cd installer
```

Install Git and Python 3.10 or newer. Start with `Start.command` on macOS, `Start.cmd` on Windows, or `sh Start.sh` on Linux. The launcher creates a new `.venv` and installs the Python requirements. Run **Check setup**, install the compiler/package tools listed in [platform setup](platforms.md), and prepare dependencies before building.

Builds still need network access, sufficient free space, and access to the configured application/plug-in repositories. A new Windows/Linux Qt WebEngine build can take considerable time. The host OS determines the installer format. Passing the test workflow does not replace a full native release build and installation check.

Do not copy an existing `.venv`, `libraries/`, `sources/`, `builds/`, `.installer_runtime/`, or `installer_database/local/`. These contain machine-specific generated state. Cloning recreates them as needed.

## Change the installer repository remote

To keep the existing Git history and send it to a new empty repository:

```sh
git remote set-url origin https://github.com/YOUR-ORG/YOUR-INSTALLER.git
git push -u origin HEAD
```

Authenticate with your own Git credential manager, GitHub CLI login, or SSH agent. Never put a token in the remote URL or a tracked file. Changing the remote preserves commit authors and history. It does not change the ManiVault/core/plug-in sources used by the installer.

## Start a new repository without old Git history

Add the source files you intend to share to Git, then create the filtered source ZIP. The export uses the current contents of tracked files:

```sh
python -m scripts.common.repository.export_source
```

Extract `builds/share/installer-source.zip` into the new project folder. It includes source, project materials, `.gitignore`, and `.manivault-root`. It excludes `.git`, `.github` (including workflows), old history, credentials, signing keys, downloads, environments, local settings, and activity logs. Text files are checked for credential patterns and shared configuration is checked for absolute paths before the ZIP is written. A normal folder copy or `git archive` includes tracked `.github` files and does not provide these filters. Changing the application source URL alone does not sanitize a folder copy.

Create the destination repository, then run these commands inside the extracted folder:

```sh
git init -b main
git add .
git commit -m "Initial installer source"
git remote add origin https://github.com/YOUR-ORG/YOUR-INSTALLER.git
git push -u origin main
```

Git may ask you to configure your commit name and email locally. Use the identity you want recorded in the new repository.

## Change application sources or branding

- `installer_database/projects.json`: project settings and repository base URLs.
- `installer_database/repositories.json`: explicit core/plug-in clone URLs and branch/tag/commit pins.
- `installer_database/dependencies.json`: reusable library versions, prerequisites, and recipes.
- `installer_database/source_pins.json`: explicitly required source overrides and compatibility patches.
- `installer_database/project_dependencies.json`: project requirements.
- `installer_database/installer_assets.json`: project-specific material paths.
- `installer_materials/projects/<project>/`: that project's artwork, splash assets, and license texts.

The interface edits these same files. An explicit **Clone URL** takes priority over a project's **Repository base URL**. Changing the base URL alone does not redirect existing explicit clone URLs. Update the affected rows when using forks and choose refs that exist in those forks. Public upstream library URLs and checksummed download pins are intentional dependencies; they are independent of the installer repository's own remote.

Keep shared file and folder paths relative to the checkout, with forward slashes in JSON. External SDK paths belong in local environment variables such as `VULKAN_SDK`. Standard OS tool locations and patterns used to relocate libraries are deliberate platform code, not a developer's saved home directory.

## Credentials and GitHub Actions

Normal local operation and the included workflows do not require personal tokens saved in this repository. GitHub repository/organization secrets, account credentials, SSH keys, and Keychain/Credential Manager entries are external to Git; cloning or using `git archive` does not transfer them. This cleanup does not delete credentials from your account or computer.

The workflows use the repository being checked out automatically and request `contents: read`. They do not embed a particular installer owner/name or reference user-configured repository secrets. The filtered export deliberately omits `.github`; add reviewed workflows separately in the destination repository if you want Actions. Private application repositories require the recipient's own authorized Git access; such credentials are not included in the source bundle.

Run the source audit before sharing:

```sh
python scripts/common/repository/audit.py
```

It checks tracked files for common token/private-key patterns, credential-bearing URLs, personal home paths, private credential files, and absolute paths in shared JSON fields. It prints file names and line numbers, never matched values. This focused check is not an exhaustive secret scanner or a scan of Git history. Sharing existing history requires reviewing that history too; the source-only ZIP provides a fresh-history alternative.

## Optional Mac signing handoff

The legacy Dropbox handoff is disabled by default and is not part of normal builds. If you deliberately enable `--upload-to-dropbox`, set `DROPBOX_UPLOAD_DIR` and `DROPBOX_SIGNED_DIR` in your local environment. `SIGNED_DEST_DIR` is optional and defaults to the selected output folder's `signed/` subfolder. No sync-folder location or account is assumed. Keep these machine settings out of shared profiles.

## Verification after cloning

```sh
python -m unittest discover -s .tests
node .tests/test_workflow_steps.js
python scripts/common/repository/audit.py
python scripts/installer_engine.py full manivault-master --dry-run
```

Use the launcher's Python environment for actual builds, as described in the main [README](../README.md). GitHub **Platform checks** exercises all three hosts and native dependency resolution; **Native release validation** builds the selected Windows/Linux project when manually triggered. See [testing](testing.md) for the remaining release checks.
