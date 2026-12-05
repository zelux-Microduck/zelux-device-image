#!/usr/bin/env python3
"""Explicit Orange Pi CAM1 preparation; never edits DT/UART or starts robotd."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

MODULES = ('imx219', 'vin_v4l2')
CONTENT = '# Orange Pi Zero 3W CAM1 / IMX219\nimx219\nvin_v4l2\n'
TARGET = 'etc/modules-load.d/zelux-camera-imx219.conf'


def executable(name):
    found = shutil.which(name)
    if found:
        return found
    for directory in ('/usr/sbin', '/sbin'):
        path = Path(directory) / name
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    raise ValueError(name + ' unavailable; install kmod')


def prepare(board, root=Path('/'), apply=False, run=subprocess.run):
    root = Path(root)
    tree = root / 'sys/firmware/devicetree/base'
    compatible = (tree / 'compatible').read_bytes().split(b'\0')
    kernel = (root / 'proc/sys/kernel/osrelease').read_text().strip()
    if (board != 'orangepi-zero3w' or b'xunlong,orangepi-zero3w' not in compatible
            or not kernel.startswith('6.6.98-vendor-sun60iw2')):
        raise ValueError('camera setup is not verified on this board/kernel')
    target = root / TARGET
    if target.is_symlink():
        raise ValueError('camera configuration symlink refused')
    if target.exists() and target.read_text() != CONTENT:
        raise ValueError('existing camera configuration differs; preserve it for review')
    modinfo = executable('modinfo')
    for module in MODULES:
        run([modinfo, module], check=True, capture_output=True, text=True)
    modprobe = executable('modprobe')
    if not apply:
        print('preview: IMX219 modules available; will persist and load imx219 then vin_v4l2')
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.zelux-camera-', dir=target.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(CONTENT)
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    # Failure is fatal to installation; installer restores the saved config.
    # Loaded kernel modules are deliberately not unloaded during rollback.
    for module in MODULES:
        run([modprobe, module], check=True, capture_output=True, text=True)
    if not (root / 'dev/video0').exists():
        raise ValueError('modules loaded but /dev/video0 absent; inspect kernel log; camera not accepted')
    print('camera modules configured and video0 present; real-frame acceptance still required')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    try:
        prepare(args.board, apply=args.apply)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        detail = (exc.stderr or '').strip() if isinstance(exc, subprocess.CalledProcessError) else ''
        parser.exit(1, 'camera preparation failed: ' + str(exc) + ('; ' + detail if detail else '') + '\n')
