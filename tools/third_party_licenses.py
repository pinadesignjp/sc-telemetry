"""Collect the full licence texts of everything the release builds bundle into one text file.

Used by the release workflow after the exe and the plugin are built:
    python tools/third_party_licenses.py third-party-licenses.txt

Python packages: from their installed metadata. Python and Tcl/Tk: from the Python installation.
Plugin: every production npm package under streamdeck/ (needs `npm ci` to have run).
"""
import json
import os
import subprocess
import sys
from importlib import metadata

PY_PACKAGES = ["grpcio", "protobuf", "websockets", "pyinstaller"]
NAMES = ("LICEN", "COPYING", "NOTICE")
HERE = os.path.dirname(os.path.abspath(__file__))
STREAMDECK = os.path.join(HERE, "..", "streamdeck")


def section(title, text):
    return f"\n{'=' * 79}\n{title}\n{'=' * 79}\n\n{text.strip()}\n"


def python_packages():
    out = []
    for name in PY_PACKAGES:
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            out.append(section(name, "(not installed in this build)"))
            continue
        files = [f for f in (dist.files or []) if any(k in f.name.upper() for k in NAMES)
                 and ".dist-info" in str(f)]
        licence = dist.metadata.get("License-Expression") or dist.metadata.get("License") or ""
        texts = []
        for f in files:
            try:
                with open(f.locate(), encoding="utf-8", errors="replace") as fh:
                    texts.append(f"--- {f.name} ---\n" + fh.read())
            except OSError:
                pass
        out.append(section(f"Python package: {dist.metadata['Name']} {dist.version}"
                           + (f" ({licence.splitlines()[0][:60]})" if licence else ""),
                           "\n\n".join(texts) or "(no licence file found in the package metadata)"))
    return out


def python_and_tk():
    base = sys.base_prefix
    out = []
    for title, path in (("Python", os.path.join(base, "LICENSE.txt")),
                        ("Tcl", os.path.join(base, "tcl", "tcl8.6", "license.terms")),
                        ("Tk", os.path.join(base, "tcl", "tk8.6", "license.terms"))):
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                out.append(section(f"{title} ({os.path.basename(path)})", f.read()))
        else:
            out.append(section(title, f"(licence file not found at {path})"))
    return out


def npm_packages():
    try:
        res = subprocess.run("npm ls --omit=dev --all --parseable", cwd=STREAMDECK, shell=True,
                             capture_output=True, text=True)
    except OSError as e:
        return [section("Stream Deck plugin packages", f"(npm not available: {e})")]
    paths = [p.strip() for p in res.stdout.splitlines()[1:] if p.strip()]     # first line = the plugin itself
    out, seen = [], set()
    for p in paths:
        try:
            with open(os.path.join(p, "package.json"), encoding="utf-8") as f:
                pkg = json.load(f)
        except (OSError, ValueError):
            continue
        key = (pkg.get("name"), pkg.get("version"))
        if key in seen:
            continue
        seen.add(key)
        texts = []
        for name in sorted(os.listdir(p)):
            if any(name.upper().startswith(k) for k in NAMES) and os.path.isfile(os.path.join(p, name)):
                with open(os.path.join(p, name), encoding="utf-8", errors="replace") as f:
                    texts.append(f.read())
        lic = pkg.get("license", "")
        out.append(section(f"npm package: {key[0]} {key[1]}" + (f" ({lic})" if isinstance(lic, str) and lic else ""),
                           "\n\n".join(texts) or f"(no licence file in the package; declared licence: {lic or 'none'})"))
    return out or [section("Stream Deck plugin packages", "(none found - was `npm ci` run in streamdeck/?)")]


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else "third-party-licenses.txt"
    parts = ["Full licence texts of the third-party software bundled in SC Telemetry.\n"
             "See THIRD_PARTY_NOTICES.md for the overview and LICENSE for this project's own licence.\n"]
    parts += python_and_tk() + python_packages() + npm_packages()
    with open(target, "w", encoding="utf-8") as f:
        f.write("".join(parts))
    print(f"wrote {target}: {sum(1 for p in parts if p.startswith(chr(10)))} sections")


if __name__ == "__main__":
    main()
