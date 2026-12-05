"""Windows Qt deployment output packaged as an NSIS setup executable."""
from pathlib import Path
import shutil
from scripts.common.packaging import publish_installer


class WindowsPackaging:
    def windows_package(self, payloads: dict[str, tuple[Path, str]], executable: str | None = None):
        if isinstance(payloads, Path):
            payloads = {self.arch: (payloads, executable or '')}
        if not payloads or set(payloads) - {'x64', 'arm64'}:
            raise ValueError('Windows packaging requires one or more x64/ARM64 payloads.')
        config = self.build / 'CPackConfig.cmake'
        package_output = self.build / 'package-output'
        package_output.mkdir(parents=True, exist_ok=True)
        name = self.profile + '_v' + self.project['App version'] + '_windows_' + ('universal' if len(payloads) > 1 else next(iter(payloads)))
        universal_stage = self.build.parent / 'windows-universal-stage'
        if universal_stage.exists(): shutil.rmtree(universal_stage)
        universal_stage.mkdir(parents=True)
        executable_names = set()
        for arch, (source, name_for_arch) in payloads.items():
            if not name_for_arch or not source.is_dir():
                raise RuntimeError(f'The {arch} Windows runtime payload is missing; build it before packaging.')
            executable_names.add(name_for_arch)
            shutil.copytree(source, universal_stage / arch)
        if len(executable_names) != 1:
            raise RuntimeError('Windows architecture payloads must use the same application executable name.')
        executable = next(iter(executable_names))
        app_label = str(self.project.get('Display name', self.profile)).replace('"', '')
        package_description = str(self.project.get('Package description') or self.project.get('Description') or f'{app_label} installer')
        shortcut = f'$SMPROGRAMS\\{app_label}.lnk'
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
                'Goto mv_native_done',
                'mv_native_x64:',
                f'CreateShortCut "{shortcut}" "$INSTDIR\\x64\\{executable}"',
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
            install_commands.append(f'CreateShortCut "{shortcut}" "$INSTDIR\\{arch}\\{executable}"')
        uninstall_commands = [f'Delete "{shortcut}"']
        values = {'CPACK_GENERATOR': 'NSIS', 'CPACK_PACKAGE_NAME': self.project.get('Display name', self.profile),
            'CPACK_PACKAGE_DESCRIPTION': package_description,
            'CPACK_PACKAGE_VERSION': self.project['App version'], 'CPACK_PACKAGE_FILE_NAME': name,
            'CPACK_PACKAGE_DIRECTORY': package_output, 'CPACK_PACKAGE_INSTALL_DIRECTORY': self.project.get('Display name', self.profile),
            'CPACK_NSIS_DISPLAY_NAME': self.project.get('Display name', self.profile), 'CPACK_NSIS_ENABLE_UNINSTALL_BEFORE_INSTALL': 'ON',
            'CPACK_NSIS_EXTRA_PREINSTALL_COMMANDS': '\n'.join(preinstall_commands),
            'CPACK_NSIS_EXTRA_INSTALL_COMMANDS': '\n'.join(install_commands),
            'CPACK_NSIS_EXTRA_UNINSTALL_COMMANDS': '\n'.join(uninstall_commands)}
        # CPack's NSIS template always emits MUI_PAGE_LICENSE. Give it a real
        # document when the project bundles one, otherwise disable that page.
        license_dir = universal_stage / next(iter(payloads)) / 'license'
        license_file = next((candidate for candidate in (license_dir / 'license.txt', license_dir / 'LICENSE', license_dir / 'License.txt') if candidate.is_file()), None)
        if license_file:
            values['CPACK_RESOURCE_FILE_LICENSE'] = license_file
        else:
            values['CPACK_NSIS_IGNORE_LICENSE_PAGE'] = 'ON'
        icon = self.context.get('assets', {}).get('Windows icon')
        if icon:
            icon_path = self.resolve(icon, self.root)
            if not icon_path.is_file(): raise RuntimeError('The configured Windows installer icon is missing.')
            values['CPACK_NSIS_MUI_ICON'] = icon_path
            values['CPACK_NSIS_MUI_UNIICON'] = icon_path
        from scripts.platforms.windows.toolchain import nsis
        makensis = nsis()
        values['CPACK_NSIS_EXECUTABLE'] = makensis
        text = '\n'.join('set(' + key + ' ' + q(value) + ')' for key, value in values.items())
        text += '\nset(CPACK_INSTALLED_DIRECTORIES ' + q(universal_stage) + ' "/")\n'
        config.write_text(text)
        artifact = package_output / (name + '.exe')
        artifact.unlink(missing_ok=True)
        self.run(['cpack', '--config', config, '-G', 'NSIS'])
        if not artifact.is_file(): raise RuntimeError('Windows packaging produced no installer.')

        publish_installer(artifact, self.output / artifact.name)
