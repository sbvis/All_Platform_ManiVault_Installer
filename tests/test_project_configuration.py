import json
import unittest
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PROJECT_NAMES = {
    "cytosplore-viewer-2026": "Cytosplore Viewer 2026",
    "cytosplore-viewer-master": "Cytosplore Viewer Master",
    "cytosplore-patchseq-100": "Cytosplore Patchseq Viewer",
    "cytosplore-patchseq-master": "Cytosplore Patchseq Viewer Master",
    "cytosplore-viewer-500": "Cytosplore Viewer 5.0",
    "manivault-151": "ManiVault Studio 1.5.1",
    "manivault-master": "ManiVault Studio Master",
    "cytosplore-evoviewer": "Cytosplore EvoViewer",
}


def load_records(filename):
    data = json.loads((ROOT / "installer_database" / filename).read_text(encoding="utf-8"))
    return data["records"]


class ProjectConfigurationTests(unittest.TestCase):
    def test_canonical_project_and_executable_names_are_unique(self):
        projects = load_records("projects.json")
        actual = {row["Profile ID"]: row for row in projects}
        self.assertEqual(set(actual), set(EXPECTED_PROJECT_NAMES))

        display_names = [row["Display name"] for row in projects]
        self.assertEqual(len(display_names), len(set(display_names)))
        for profile, expected in EXPECTED_PROJECT_NAMES.items():
            with self.subTest(profile=profile):
                self.assertEqual(actual[profile]["Display name"], expected)
                self.assertEqual(actual[profile]["Executable name"], expected)

    def test_every_enabled_clone_pin_targets_its_project_repository(self):
        projects = {row["Profile ID"]: row for row in load_records("projects.json")}
        repositories = load_records("repositories.json")
        seen_destinations = set()

        for row in repositories:
            profile = row["Profile ID"]
            self.assertIn(profile, projects, f"orphan repository row: {row}")
            if str(row.get("Enabled", "")).lower() not in {"true", "yes", "1"}:
                continue

            repo = row["Repository"]
            ref = row["Ref"]
            url = row["Clone URL"]
            with self.subTest(profile=profile, repository=repo):
                self.assertTrue(repo and repo.strip() == repo)
                self.assertNotIn("/", repo)
                self.assertNotIn("\\", repo)
                self.assertTrue(ref and ref.strip() == ref)
                parsed = urlparse(url)
                self.assertEqual(parsed.scheme, "https")
                self.assertEqual(parsed.netloc.lower(), "github.com")
                self.assertEqual(parsed.path.rstrip("/").split("/")[-1], f"{repo}.git")

                destination = (projects[profile]["Source root"], repo.casefold())
                self.assertNotIn(destination, seen_destinations)
                seen_destinations.add(destination)

        for profile, project in projects.items():
            core = [row for row in repositories if row["Profile ID"] == profile and row.get("Group") == "core" and row.get("Enabled") is True]
            with self.subTest(profile=profile):
                self.assertEqual(len(core), 1)
                self.assertEqual(core[0]["Repository"], "core")
                self.assertEqual(core[0]["Ref"], project["Core ref"])


if __name__ == "__main__":
    unittest.main()
