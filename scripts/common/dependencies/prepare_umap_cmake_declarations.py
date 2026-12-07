#!/usr/bin/env python3
"""Disable upstream UMAP patches when the matching central patched source is installed."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re


def prepare(declarations: Path, manifest: Path, requirements_file: Path,
            libraries: Path, project: str) -> None:
    text = declarations.read_text(encoding="utf-8")
    registry = json.loads(manifest.read_text(encoding="utf-8"))["dependencies"]
    requirements = json.loads(requirements_file.read_text(encoding="utf-8")).get("records", [])
    for dependency in registry:
        name = str(dependency["name"])
        if name not in {"umappp", "knncolle_hnsw", "knncolle_annoy"} or not dependency.get("patch_file"):
            continue
        assigned = [row for row in requirements if row.get("Kind") == "pin"
                    and row.get("Dependency") == name and row.get("Required")]
        if project and project != "workspace" and assigned:
            matching = next((row for row in assigned if row.get("Profile ID") == project), None)
            if matching is None:
                continue
            expected_version = str(dependency.get("version") or dependency.get("git_tag") or "")
            if expected_version != matching.get("Version"):
                raise ValueError(
                    f"{project} requires {name} {matching.get('Version')}; "
                    f"registered version is {expected_version}"
                )

        source = libraries / str(dependency["source"])
        marker = source / str(dependency.get("version_file", ".installer-version"))
        expected = str(dependency.get("version") or dependency.get("git_tag") or "")
        if not source.is_dir() or not marker.is_file() or marker.read_text(encoding="utf-8").strip() != expected:
            continue

        pattern = re.compile(
            r"^([ \t]*)fetch_cpm_repo_patch\(\s*"
            + re.escape(name)
            + r"\s+(\"[^\"]+\")\s+([^\s)]+)\s+\"[^\"]+\"\s*\)",
            re.MULTILINE,
        )
        text, replacements = pattern.subn(
            lambda match: f"{match.group(1)}fetch_cpm_repo({name} {match.group(2)} {match.group(3)})",
            text,
        )
        already_prepared = re.findall(
            r"^[ \t]*fetch_cpm_repo\(\s*" + re.escape(name) + r"\s+",
            text,
            re.MULTILINE,
        )
        if replacements > 1 or len(already_prepared) != 1:
            raise ValueError(
                f"Expected one patch declaration or one already prepared declaration for {name}; "
                f"found {replacements} patch declarations and {len(already_prepared)} prepared declarations."
            )

    if declarations.read_text(encoding="utf-8") != text:
        declarations.write_text(text, encoding="utf-8")
    print("Central-patch protection prepared for UMAPPP, HNSW and Annoy.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("declarations", type=Path)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--requirements", type=Path, required=True)
    parser.add_argument("--libraries", type=Path, required=True)
    parser.add_argument("--project", default="")
    args = parser.parse_args()
    prepare(args.declarations, args.manifest, args.requirements, args.libraries, args.project)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        raise SystemExit(f"UMAP dependency preparation failed: {exc}") from None
