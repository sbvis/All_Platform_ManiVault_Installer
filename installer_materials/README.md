# Installer materials

Every project owns its materials under `projects/<project>/`: app and project JSON, `macos/`, `windows/`, and `linux/` for platform-specific icons and installer artwork, `assets/` for splash screens and logos, and `license/` for application and third-party license texts. Keep platform-specific files inside their matching folder, even when a project currently uses only one native package target. Each `InstallerAssets` row points to that project’s files and folders.

Projects have independent copies, even when their initial artwork or license texts match. Editing one project does not change another. New projects copy their selected template’s complete materials folder, including assets and licenses.
