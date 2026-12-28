"""Collect the licence texts of everything inside the built app into one file.

python packaging/licenses.py OUTPUT    (needs cargo; called by build.ps1)
"""

import importlib.metadata
import json
import os
import subprocess
import sys

HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "installer-helper")
TARGET = "x86_64-pc-windows-gnu"
NAMES = ("license", "licence", "copying", "notice", "unlicense")


def main(output):
    data = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--format-version", "1", "--locked", "--filter-platform", TARGET],
        cwd=HELPER,
    ))
    used = {node["id"] for node in data["resolve"]["nodes"]}
    texts = {}  # licence text -> packages, so that each text is printed once
    listing = []
    for package in sorted(data["packages"], key=lambda p: (p["name"], p["version"])):
        if package["id"] not in used or package["source"] is None:
            continue
        label = f"{package['name']} {package['version']}"
        source = f"https://crates.io/crates/{package['name']}/{package['version']}"
        listing.append(f"{label}  [{package['license'] or 'see text'}]  {source}")
        folder = os.path.dirname(package["manifest_path"])
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if name.lower().startswith(NAMES) and os.path.isfile(path):
                with open(path, encoding="utf-8", errors="replace") as fh:
                    texts.setdefault(fh.read().strip(), []).append(label)
    for name in ("pillow", "tkinterdnd2", "pyinstaller"):
        package = importlib.metadata.distribution(name)
        label = f"{name} {package.version}"
        listing.append(f"{label}  https://pypi.org/project/{name}/{package.version}/")
        found = [f for f in package.files if os.path.basename(f).lower().startswith(NAMES)]
        if not found:
            sys.exit(f"no licence text found for {label}")
        for file in found:
            texts.setdefault(file.read_text(encoding="utf-8").strip(), []).append(label)
    python_license = os.path.join(sys.base_prefix, "LICENSE.txt")
    if os.path.isfile(python_license):
        with open(python_license, encoding="utf-8", errors="replace") as fh:
            texts[fh.read().strip()] = ["Python and the libraries it includes"]

    line = "=" * 78
    with open(output, "w", encoding="utf-8", newline="\n") as out:
        out.write(
            "LokPix IPA Generator includes the open-source software below.\n"
            "The source code of each package, unchanged, is at the address next to it.\n"
            "This includes the packages under the Mozilla Public License 2.0 (MPL-2.0).\n\n"
        )
        out.write("\n".join(listing) + "\n")
        for text, labels in texts.items():
            out.write(f"\n{line}\n{', '.join(labels)}\n{line}\n\n{text}\n")
    print(f"{len(listing)} packages, {len(texts)} licence texts")


if __name__ == "__main__":
    main(sys.argv[1])
