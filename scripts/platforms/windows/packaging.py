"""Windows Qt deployment output packaged as an NSIS setup executable."""
from pathlib import Path
import base64
import shutil
import subprocess
import tempfile
import uuid
from scripts.common.filesystem import remove_tree
from scripts.common.packaging import publish_installer


def uninstall_process_commands(executable: str) -> list[str]:
    """Ask the app to close before NSIS removes files locked by Windows."""
    process_name = Path(executable).name.removesuffix(Path(executable).suffix).replace("'", "''")
    if not process_name:
        return []
    probe_script = (
        f"$name='{process_name}'; $items=Get-Process -Name $name -ErrorAction SilentlyContinue; "
        "if (-not $items) { exit 0 }; "
        "foreach ($item in $items) { if ($item.MainWindowHandle -ne 0) { [void]$item.CloseMainWindow() } }; "
        "$until=(Get-Date).AddSeconds(8); "
        "do { Start-Sleep -Milliseconds 250; $items=Get-Process -Name $name -ErrorAction SilentlyContinue } "
        "while ($items -and (Get-Date) -lt $until); "
        "if ($items) { exit 2 }; exit 0"
    )
    verify_script = (
        f"$items=Get-Process -Name '{process_name}' -ErrorAction SilentlyContinue; "
        "if ($items) { exit 2 }; exit 0"
    )
    encoded_probe = base64.b64encode(probe_script.encode("utf-16le")).decode("ascii")
    encoded_verify = base64.b64encode(verify_script.encode("utf-16le")).decode("ascii")

    def powershell(encoded: str) -> str:
        return (
            "nsExec::ExecToStack /TIMEOUT=15000 "
            f"'\"$SYSDIR\\WindowsPowerShell\\v1.0\\powershell.exe\" "
            f"-NoLogo -NoProfile -NonInteractive -EncodedCommand {encoded}'"
        )

    image_name = Path(executable).name.replace('"', '')
    return [
        powershell(encoded_probe),
        "Pop $R0",
        "Pop $R1",
        'StrCmp $R0 "0" mv_uninstall_app_closed',
        'MessageBox MB_ICONEXCLAMATION|MB_YESNO "The application is still open. Close it now to finish uninstalling? Save your work before continuing." IDYES mv_uninstall_force_close IDNO mv_uninstall_cancel',
        "mv_uninstall_force_close:",
        "nsExec::ExecToStack /TIMEOUT=15000 "
        f"'\"$SYSDIR\\taskkill.exe\" /IM \"{image_name}\" /T /F'",
        "Pop $R0",
        "Pop $R1",
        "Sleep 500",
        powershell(encoded_verify),
        "Pop $R0",
        "Pop $R1",
        'StrCmp $R0 "0" mv_uninstall_app_closed',
        'MessageBox MB_ICONSTOP "Windows could not close the application. Close it manually, then run Uninstall again."',
        "Abort",
        "mv_uninstall_cancel:",
        "Abort",
        "mv_uninstall_app_closed:",
    ]


class WindowsPackaging:
    def prepare_windows_artwork(self, core_source: Path | None = None):
        assets = self.context.get('assets', {})
        asset_directory = self.resolve(str(assets.get('Assets directory') or ''), self.root / 'installer_materials' / 'projects' / self.profile / 'assets')
        custom_icon = str(assets.get('Windows icon') or '').strip()
        icon_setting = self.resolve(custom_icon, self.root) if custom_icon else None
        brand_candidates = [asset_directory / filename for filename in ('Cytosplore.png', 'ManiVault.png', 'icon.png', 'app.png')]
        logo = icon_setting if icon_setting and icon_setting.suffix.lower() != '.ico' else next((path for path in brand_candidates if path.is_file()), None)
        if not (logo and logo.is_file()): logo = None
        custom_sidebar = str(assets.get('Windows installer background') or '').strip()
        custom_header = str(assets.get('Windows installer header image') or '').strip()
        artwork_directory = self.build / 'windows-installer-artwork'
        script = self.root / 'scripts/platforms/windows/installer_artwork.ps1'
        shell = shutil.which('pwsh') or shutil.which('powershell')
        if not shell:
            raise RuntimeError('PowerShell is required to prepare Windows installer artwork.')
        sidebar_source = self.resolve(custom_sidebar, self.root) if custom_sidebar else asset_directory / 'SplashScreenBackground.png'
        header_source = self.resolve(custom_header, self.root) if custom_header else None
        command = [shell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(script),
            '-OutputDirectory', str(artwork_directory), '-Title', str(self.project.get('Display name', self.profile)),
            '-LogoPath', str(logo) if logo else '', '-SidebarSource', str(sidebar_source) if sidebar_source.is_file() else '',
            '-HeaderSource', str(header_source) if header_source and header_source.is_file() else '']
        subprocess.run(command, check=True, capture_output=True, text=True)
        generated_icon = artwork_directory / 'application.ico'
        icon_path = icon_setting if icon_setting and icon_setting.suffix.lower() == '.ico' else generated_icon
        if core_source is not None and icon_path.is_file():
            core_icon = core_source / 'res/icons/AppIcon.ico'
            if core_icon.parent.is_dir(): shutil.copy2(icon_path, core_icon)
        return icon_path, artwork_directory / 'welcome-finish.bmp', artwork_directory / 'header.bmp'

    def windows_package(self, payloads: dict[str, tuple[Path, str]], executable: str | None = None):
        if isinstance(payloads, Path):
            payloads = {self.arch: (payloads, executable or '')}
        if not payloads or set(payloads) - {'x64', 'arm64'}:
            raise ValueError('Windows packaging requires one or more x64/ARM64 payloads.')
        config = self.build / 'CPackConfig.cmake'
        package_output = self.build / 'package-output'
        package_output.mkdir(parents=True, exist_ok=True)
        name = self.profile + '_v' + self.project['App version'] + '_windows_' + ('universal' if len(payloads) > 1 else next(iter(payloads)))
        # Each packaging run gets an isolated stage. A fixed path can collide
        # with another profile/run, while unique stages ensure old payloads
        # can never leak into a newly generated setup.
        universal_stage = self.build.parent / ('windows-package-stage-' + uuid.uuid4().hex[:12])
        universal_stage.mkdir(parents=True)
        executable_names = set()
        is_universal = len(payloads) > 1
        for arch, (source, name_for_arch) in payloads.items():
            if not name_for_arch or not source.is_dir():
                raise RuntimeError(f'The {arch} Windows runtime payload is missing; build it before packaging.')
            executable_names.add(name_for_arch)
            shutil.copytree(source, universal_stage / arch if is_universal else universal_stage,
                            dirs_exist_ok=not is_universal)
        if len(executable_names) != 1:
            raise RuntimeError('Windows architecture payloads must use the same application executable name.')
        executable = next(iter(executable_names))
        app_label = str(self.project.get('Display name', self.profile)).replace('"', '')
        package_description = str(self.project.get('Package description') or self.project.get('Description') or f'{app_label} installer')
        install_relative = f'{next(iter(payloads))}\\' if is_universal else ''
        installed_executable = install_relative + executable
        shortcut = f'$SMPROGRAMS\\$STARTMENU_FOLDER\\{app_label}.lnk'
        desktop_shortcut = f'$DESKTOP\\{app_label}.lnk'
        def q(value): return '[==[' + str(value).replace('\\', '/') + ']==]'
        install_commands = [
            "System::Call 'kernel32::IsWow64Process2(p -1, *i .r0, *i .r1)i.r2'",
        ]
        preinstall_commands = [
            "System::Call 'kernel32::IsWow64Process2(p -1, *i .r0, *i .r1)i.r2'",
            'StrCmp $1 "332" mv_reject_x86 mv_check_supported',
            'mv_reject_x86:',
            'MessageBox MB_ICONSTOP "This build requires 64-bit Windows."',
            'Abort',
            'mv_check_supported:',
        ]
        if set(payloads) == {'x64', 'arm64'}:
            install_commands += [
                'StrCmp $1 "43620" mv_native_arm64 mv_native_x64',
                'mv_native_arm64:',
                f'CreateShortCut "{shortcut}" "$INSTDIR\\arm64\\{executable}"',
                f'CreateShortCut "{desktop_shortcut}" "$INSTDIR\\arm64\\{executable}"',
                'Goto mv_native_done',
                'mv_native_x64:',
                f'CreateShortCut "{shortcut}" "$INSTDIR\\x64\\{executable}"',
                f'CreateShortCut "{desktop_shortcut}" "$INSTDIR\\x64\\{executable}"',
                'mv_native_done:',
            ]
        else:
            arch = next(iter(payloads))
            if arch == 'arm64':
                preinstall_commands += [
                    'StrCmp $1 "43620" mv_supported_arm64 mv_reject_non_arm64',
                    'mv_reject_non_arm64:',
                    'MessageBox MB_ICONSTOP "This setup contains ARM64 only. Select an architecture supported by this Windows computer."',
                    'Abort',
                    'mv_supported_arm64:',
                ]
            install_commands += [
                f'CreateShortCut "{shortcut}" "$INSTDIR\\{install_relative}{executable}"',
                f'CreateShortCut "{desktop_shortcut}" "$INSTDIR\\{install_relative}{executable}"',
            ]
        uninstall_commands = uninstall_process_commands(executable) + [
            f'Delete "{shortcut}"', f'Delete "{desktop_shortcut}"']
        values = {'CPACK_GENERATOR': 'NSIS', 'CPACK_PACKAGE_NAME': self.project.get('Display name', self.profile),
            'CPACK_PACKAGE_DESCRIPTION': package_description,
            'CPACK_PACKAGE_VERSION': self.project['App version'], 'CPACK_PACKAGE_FILE_NAME': name,
            'CPACK_PACKAGE_DIRECTORY': package_output, 'CPACK_PACKAGE_INSTALL_DIRECTORY': self.project.get('Display name', self.profile),
            'CPACK_NSIS_INSTALL_ROOT': '$PROGRAMFILES64',
            'CPACK_NSIS_EXECUTABLES_DIRECTORY': '.',
            'CPACK_NSIS_PACKAGE_NAME': app_label,
            'CPACK_NSIS_UNINSTALL_NAME': 'Uninstall',
            'CPACK_NSIS_DISPLAY_NAME': self.project.get('Display name', self.profile), 'CPACK_NSIS_ENABLE_UNINSTALL_BEFORE_INSTALL': 'ON',
            'CPACK_NSIS_WELCOME_TITLE': str(self.context.get('assets', {}).get('Windows welcome title') or f'Welcome to {app_label} Setup'),
            'CPACK_NSIS_FINISH_TITLE': str(self.context.get('assets', {}).get('Windows finish title') or f'{app_label} is ready'),
            'CPACK_NSIS_EXTRA_PREINSTALL_COMMANDS': '\n'.join(preinstall_commands),
            'CPACK_NSIS_EXTRA_INSTALL_COMMANDS': '\n'.join(install_commands),
            'CPACK_NSIS_EXTRA_UNINSTALL_COMMANDS': '\n'.join(uninstall_commands)}
        # CPack's NSIS template always emits MUI_PAGE_LICENSE. Give it a real
        # document when the project bundles one, otherwise disable that page.
        license_dir = universal_stage / next(iter(payloads)) / 'license' if is_universal else universal_stage / 'license'
        license_file = next((candidate for candidate in (license_dir / 'license.txt', license_dir / 'LICENSE', license_dir / 'License.txt') if candidate.is_file()), None)
        if license_file:
            values['CPACK_RESOURCE_FILE_LICENSE'] = license_file
        else:
            values['CPACK_NSIS_IGNORE_LICENSE_PAGE'] = 'ON'
        icon_path, sidebar_path, header_path = self.prepare_windows_artwork()
        installed_icon_name = 'Application.ico'
        if icon_path.is_file(): shutil.copy2(icon_path, universal_stage / installed_icon_name)
        if icon_path.is_file():
            values['CPACK_NSIS_MUI_ICON'] = icon_path
            values['CPACK_NSIS_MUI_UNIICON'] = icon_path
            values['CPACK_NSIS_INSTALLED_ICON_NAME'] = installed_icon_name
        if sidebar_path.is_file(): values['CPACK_NSIS_MUI_WELCOMEFINISHPAGE_BITMAP'] = sidebar_path
        if header_path.is_file(): values['CPACK_NSIS_MUI_HEADERIMAGE'] = header_path
        # A universal installer selects its native payload at install time.
        # Give its finish-page checkbox a small architecture-aware launcher;
        # single-architecture setups can launch the app executable directly.
        if is_universal:
            launch_script = universal_stage / 'LaunchApplication.cmd'
            launch_script.write_text(
                '@echo off\r\n'
                'if /I "%PROCESSOR_ARCHITECTURE%"=="ARM64" goto mv_arm64\r\n'
                'if /I "%PROCESSOR_ARCHITEW6432%"=="ARM64" goto mv_arm64\r\n'
                'start "" "%~dp0x64\\' + executable + '" %*\r\n'
                'exit /b\r\n'
                ':mv_arm64\r\n'
                'start "" "%~dp0arm64\\' + executable + '" %*\r\n',
                encoding='utf-8')
            values['CPACK_NSIS_MUI_FINISHPAGE_RUN'] = 'LaunchApplication.cmd'
        else:
            values['CPACK_NSIS_MUI_FINISHPAGE_RUN'] = executable
        from scripts.platforms.windows.toolchain import nsis
        makensis = nsis()
        values['CPACK_NSIS_EXECUTABLE'] = makensis
        artifact = package_output / (name + '.exe')
        artifact.unlink(missing_ok=True)
        # NSIS (including the current CPack integration) still opens staged
        # payload files through MAX_PATH-limited Win32 APIs. The normal CPack
        # location adds `_CPack_Packages/NSIS/<package-name>` to the project
        # build path and can push otherwise ordinary assets over 260 chars.
        # Keep CPack's working tree in the user's short temporary directory;
        # the completed installer is moved back into package-output below.
        with tempfile.TemporaryDirectory(prefix='mvcp-') as package_work:
            cpack_directory = Path(package_work)
            values['CPACK_PACKAGE_DIRECTORY'] = cpack_directory
            text = '\n'.join('set(' + key + ' ' + q(value) + ')' for key, value in values.items())
            text += '\nset(CPACK_INSTALLED_DIRECTORIES ' + q(universal_stage) + ' "/")\n'
            config.write_text(text)
            cpack_artifact = cpack_directory / artifact.name
            self.run(['cpack', '--config', config, '-G', 'NSIS'])
            if not cpack_artifact.is_file(): raise RuntimeError('Windows packaging produced no installer.')
            shutil.move(str(cpack_artifact), str(artifact))

        publish_installer(artifact, self.output / artifact.name)
        remove_tree(universal_stage)
