#!/usr/bin/env python3
"""Copy or fetch the pinned Linux 6.6.98 Orange Pi AIC3X sources and their license."""

import argparse
import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen


COMMIT = "2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f"
BASE_URL = f"https://raw.githubusercontent.com/orangepi-xunlong/linux-orangepi/{COMMIT}"
FILES = {
    "sound/soc/codecs/tlv320aic3x.c": "bdf745e8e2fa21d7f48477fbcf79e13504de5e79b67d9a78701d7c6de4d666c8",
    "sound/soc/codecs/tlv320aic3x-i2c.c": "f35d261097bfa7a869f7230b2fd25ddac1d85ff59084abd3c765b5d259c109eb",
    "sound/soc/codecs/tlv320aic3x.h": "688ef57731907961393f0c08eda66cf4d8e79c57f8886e1a8c2f74df023edf2d",
    "LICENSES/preferred/GPL-2.0": "f6b78c087c3ebdf0f3c13415070dd480a3f35d8fc76f3d02180a407c1c812f79",
}


def verify(relative, content):
    if hashlib.sha256(content).hexdigest() != FILES[relative]:
        raise ValueError(f"SHA-256 mismatch for {relative}")


def verify_tree(directory):
    for relative in FILES:
        verify(relative, (directory / relative).read_bytes())


def fetch(output, source=None):
    if output.exists():
        verify_tree(output)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as work:
        stage = Path(work) / "source"
        for relative in FILES:
            if source is None:
                with urlopen(f"{BASE_URL}/{relative}", timeout=30) as response:
                    content = response.read(256 * 1024)
            else:
                content = (source / relative).read_bytes()
            verify(relative, content)
            dest = stage / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
        stage.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path, help="new source directory, or a previously fetched copy to verify")
    mode.add_argument("--verify", type=Path, help="verify an existing source directory without downloading")
    parser.add_argument("--copy-from", type=Path, help="use local source files without network access")
    args = parser.parse_args()
    if args.verify and args.copy_from:
        parser.error("--copy-from requires --output")
    directory = (args.verify or args.output).resolve()
    try:
        if args.verify:
            verify_tree(directory)
        else:
            fetch(directory, args.copy_from)
    except (OSError, ValueError) as exc:
        sys.exit(f"Source preparation failed: {exc}")
    print(f"Verified Orange Pi Linux 6.6.98 AIC3X sources at {directory} (commit {COMMIT}).")


if __name__ == "__main__":
    main()
