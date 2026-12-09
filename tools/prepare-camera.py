#!/usr/bin/env python3
"""Explicit Orange Pi CAM1 preparation; never edits DT/UART or starts robotd."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

MODULES = ('imx219', 'vin_v4l2')
CONTENT = '# Orange Pi Zero 3W CAM1 / IMX219\n' + '\n'.join(MODULES) + '\n'
TARGET = 'etc/modules-load.d/zelux-camera-imx219.conf'
NODE_WAIT_SECONDS = 3


def executable(name):
    found = shutil.which(name)
    if found:
        return found
    for directory in ('/usr/sbin', '/sbin'):
        path = Path(directory) / name
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    raise ValueError(name + ' unavailable; install kmod')


def existing_module_config(target):
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise ValueError('regular camera configuration file required')
    if not target.exists():
        return False
    lines = (line.strip() for line in target.read_text().splitlines())
    if tuple(line for line in lines if line and not line.startswith(('#', ';'))) != MODULES:
        raise ValueError('existing camera configuration differs; preserve it for review')
    return True


def persist_modules(target):
    if existing_module_config(target):
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.zelux-camera-', dir=target.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(CONTENT)
        os.chmod(temporary, 0o644)
        try:
            os.link(temporary, target)
        except FileExistsError:
            # An overlapping installation may have completed the same file.
            if not existing_module_config(target):
                raise
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def cam1_node(root):
    # On the supported vendor DT, CAM1 is VIN controller 0. Its V4L2 class
    # name is stable even if a UVC camera takes the preferred /dev/video0.
    for name in (root / 'sys/class/video4linux').glob('video[0-9]*/name'):
        try:
            if name.read_bytes().strip() == b'vin_video0':
                device = root / 'dev' / name.parent.name
                if device.exists():
                    return device
        except FileNotFoundError:
            continue  # A device disappeared during enumeration.
    return None


def prepare(board, root=Path('/'), apply=False, run=subprocess.run):
    root = Path(root)
    tree = root / 'sys/firmware/devicetree/base'
    compatible = (tree / 'compatible').read_bytes().split(b'\0')
    kernel = (root / 'proc/sys/kernel/osrelease').read_text().strip()
    if (board != 'orangepi-zero3w' or b'xunlong,orangepi-zero3w' not in compatible
            or not kernel.startswith('6.6.98-vendor-sun60iw2')):
        raise ValueError('camera setup is not verified on this board/kernel')
    target = root / TARGET
    existing_module_config(target)
    modinfo = executable('modinfo')
    for module in MODULES:
        run([modinfo, module], check=True, capture_output=True, text=True)
    modprobe = executable('modprobe')
    if not apply:
        print('preview: IMX219 modules available; will load imx219 then vin_v4l2 and persist after CAM1 appears')
        return
    for module in MODULES:
        run([modprobe, module], check=True, capture_output=True, text=True)
    deadline = time.monotonic() + NODE_WAIT_SECONDS
    while (device := cam1_node(root)) is None:
        if time.monotonic() >= deadline:
            raise ValueError('modules loaded but CAM1 VIN capture node absent; inspect kernel log')
        time.sleep(0.1)
    persist_modules(target)
    print(f'camera modules configured; CAM1 at /dev/{device.name}; real-frame acceptance still required')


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
