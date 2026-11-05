"""Windows Qt deployment output packaged as an NSIS setup executable."""
from pathlib import Path
import os
import shutil
from installer_runtime.common.platform import architecture
from scripts.common.packaging import publish_installer


class WindowsPackaging:
    def windows_package(self, stage: Path, executable: str):
        config = self.build / 'CPackConfig.cmake'
        package_output = self.build / 'package-output'
        package_output.mkdir(parents=True, exist_ok=True)
        name = self.profile + '_v' + self.project['App version'] + '_windows_' + self.arch
        def q(value): return '[==[' + str(value).replace('\\', '/') + ']==]'
        values = {'CPACK_GENERATOR': 'NSIS', 'CPACK_PACKAGE_NAME': self.project.get('Display name', self.profile),
            'CPACK_PACKAGE_VERSION': self.project['App version'], 'CPACK_PACKAGE_FILE_NAME': name,
            'CPACK_PACKAGE_DIRECTORY': package_output, 'CPACK_PACKAGE_INSTALL_DIRECTORY': self.project.get('Display name', self.profile),
            'CPACK_NSIS_DISPLAY_NAME': self.project.get('Display name', self.profile), 'CPACK_NSIS_ENABLE_UNINSTALL_BEFORE_INSTALL': 'ON'}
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
        text += '\nset(CPACK_INSTALLED_DIRECTORIES ' + q(stage) + ' "/")\nset(CPACK_PACKAGE_EXECUTABLES ' + q(executable.removesuffix('.exe')) + ' ' + q(self.project.get('Display name', self.profile)) + ')\n'
        config.write_text(text)
        artifact = package_output / (name + '.exe')
        artifact.unlink(missing_ok=True)
        self.run(['cpack', '--config', config, '-G', 'NSIS'])
        if not artifact.is_file(): raise RuntimeError('Windows packaging produced no installer.')

        publish_installer(artifact, self.output / artifact.name)
