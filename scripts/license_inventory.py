#!/usr/bin/env python3
"""Record installed dependency metadata and license texts. Run after lockfile changes."""

import importlib.metadata
import json
from pathlib import Path

root = Path(__file__).resolve().parent.parent
records = []
notices = []
lock = json.loads((root / "frontend/package-lock.json").read_text())
for location, entry in lock["packages"].items():
    if not location:
        continue
    path = root / "frontend" / location
    manifest = path / "package.json"
    metadata = json.loads(manifest.read_text()) if manifest.exists() else entry
    name = metadata.get("name", location.split("node_modules/")[-1])
    records.append(
        {
            "ecosystem": "npm",
            "name": name,
            "version": entry.get("version"),
            "license": metadata.get("license", entry.get("license", "REVIEW")),
            "installed": manifest.exists(),
        }
    )
    if manifest.exists():
        for file in path.iterdir():
            if file.is_file() and file.name.upper().startswith(("LICENSE", "COPYING", "NOTICE", "OFL")):
                notices.append(f"\n## {name} / {file.name}\n\n" + file.read_text(errors="replace"))
    if name == "pdfjs-dist":
        for file in sorted((path / "standard_fonts").glob("LICENSE*")):
            notices.append(f"\n## {name} / standard_fonts/{file.name}\n\n" + file.read_text())
for package in sorted(importlib.metadata.distributions(), key=lambda p: p.metadata["Name"].lower()):
    md = package.metadata
    license_name = (
        md.get("License-Expression")
        or md.get("License")
        or "; ".join(c for c in md.get_all("Classifier", []) if c.startswith("License ::"))
        or "REVIEW"
    )
    records.append(
        {
            "ecosystem": "python",
            "name": md["Name"],
            "version": package.version,
            "license": license_name,
            "installed": True,
        }
    )
    for file in package.files or []:
        if ".dist-info/" in str(file) and any(
            part.lower()
            in {"licenses", "license", "license.txt", "license.md", "copying", "notice", "copying.lesser"}
            for part in file.parts
        ):
            path = package.locate_file(file)
            if path.is_file() and path.stat().st_size < 300_000:
                notices.append(f"\n## {md['Name']} / {file}\n\n" + path.read_text(errors="replace"))
(root / "docs/licenses/inventory.json").write_text(json.dumps(records, indent=2) + "\n")
combined = "Third-party license texts from the installed locked dependencies.\n" + "".join(notices)
(root / "docs/licenses/THIRD_PARTY_NOTICES.txt").write_text(
    "\n".join(line.rstrip() for line in combined.splitlines()).rstrip() + "\n"
)
print(f"Recorded {len(records)} dependency entries and {len(notices)} license/notice texts.")
