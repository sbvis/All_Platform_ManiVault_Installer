# Installer materials

Each profile keeps its branding assets in a dedicated directory. `installer_database/installer_assets.json` is the authoritative mapping from profile to materials.

## Layout

- `assets/` contains shared source artwork and other application resources used during build preparation.
- `license/` contains the license files staged with the installed application.
- `macos/` contains the application icon, DMG background, and Finder folder icons.
- `windows/` contains the application icon and installer background artwork. The installer generator also supports a custom header image.
- `linux/` contains the desktop/AppImage application icon.
- `app.json` and `projects.json` are the application configuration and project catalog consumed by the packaged product.

Keep text and images profile-specific where the applications have different names or brands. The UI's installer-material fields let maintainers change asset paths and installer welcome/finish titles without editing packaging code. Shared images may remain in `assets/` and can be referenced by multiple profiles.
