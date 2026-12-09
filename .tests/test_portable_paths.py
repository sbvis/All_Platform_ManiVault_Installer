import unittest
from pathlib import Path
from installer_runtime.common.portable_paths import portable_path, display_text

class PortablePathsTests(unittest.TestCase):
    def test_workspace_and_home(self):
        root = Path.home() / "installer-workspace"
        self.assertEqual(portable_path(root / "application" / "app.dmg", root), "application/app.dmg")
        self.assertEqual(portable_path(Path.home() / "Downloads", root), "~/Downloads")

    def test_logs_hide_machine_paths_and_keep_urls(self):
        root = Path.home() / "installer-workspace"
        text = f'{root}/sources/Core failed using {Path.home()}/SDK/tool https://github.com/example/repo /unknown/machine/build/file.cpp C:\\Builds\\project\\file.cpp'
        result = display_text(text, root)
        self.assertNotIn(str(root), result)
        self.assertNotIn(str(Path.home()), result)
        self.assertNotIn("/unknown/machine", result)
        self.assertNotIn("C:", result)
        self.assertIn("https://github.com/example/repo", result)
        self.assertIn("./sources/Core", result)
        self.assertEqual(display_text(result, root), result)
