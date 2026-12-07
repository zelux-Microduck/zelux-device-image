#!/usr/bin/env python3
"""Copy the D1 audio runtime from a checkout or extracted installation package."""

import argparse
from pathlib import Path
import runpy
import shutil
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TOOLS = (
    "tools/install-orangepi-audio.py",
    "tools/prepare-orangepi-audio.py",
    "tools/build-orangepi-aic3x.py",
    "tools/fetch-orangepi-aic3x.py",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="list paths for the install rollback manifest")
    mode.add_argument("--output", type=Path, help="stage the files below this directory")
    args = parser.parse_args()
    source = runpy.run_path(str(ROOT / "tools/fetch-orangepi-aic3x.py"))
    files = [*TOOLS, "device-tree/overlays/sun60i-a733-d1-aic3104.dts",
             *("vendor-source/" + name for name in source["FILES"])]
    if args.list:
        print("\n".join(files))
        return
    source["verify_tree"](ROOT / "vendor-source")
    for relative in files:
        dest = args.output / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
            staged = Path(tmp.name)
        try:
            shutil.copyfile(ROOT / relative, staged)
            staged.chmod(0o644)
            staged.replace(dest)
        finally:
            staged.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
