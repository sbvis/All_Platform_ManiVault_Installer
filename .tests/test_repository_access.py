import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "installer_engine_repository_access_test",
    ROOT / "scripts/common/workflow/installer_engine.py",
)
engine = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(engine)


class RepositoryAccessTests(unittest.TestCase):
    def test_authentication_failures_explain_private_access_and_git_login(self):
        guidance = engine.repository_access_guidance(
            "FeatureExplorer",
            "https://github.com/ManiVaultStudio/FeatureExplorer.git",
            "fatal: could not read Username for 'https://github.com': Device not configured",
        )
        self.assertIn("may be private, renamed, or unavailable", guidance)
        self.assertIn("gh auth login", guidance)
        self.assertIn("gh auth setup-git", guidance)
        self.assertIn("does not store GitHub passwords or tokens", guidance)

    def test_unrelated_git_failures_are_not_mislabeled_as_authentication(self):
        self.assertIsNone(engine.repository_access_guidance(
            "FeatureExplorer", "https://github.com/ManiVaultStudio/FeatureExplorer.git",
            "fatal: unable to access: Could not resolve host: github.com",
        ))


if __name__ == "__main__":
    unittest.main()
