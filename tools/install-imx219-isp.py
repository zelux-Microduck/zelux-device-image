#!/usr/bin/env python3
"""Validate a bundled camera-only ISP runtime; opt-in local installation, no service actions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time

NAMES = ('libAWIspApi.so', 'libisp.so', 'libisp_ini.so')
VERSION = 'radxa-516fd744-imx219-1080p-interval1'


def verify(source):
    manifest = json.loads((source / 'manifest.json').read_text())
    if (manifest.get('schema') != 'zelux.camera-isp-build/v1'
            or manifest.get('source_commit') != '516fd7443810e0807b289829dbae1ae5a62e0cb5'
            or manifest.get('archive_sha256') != 'f02c6b51b3943566e4f7a1705c66fd8c08739c4588f7900ac933ec531aa50f0b'
            or manifest.get('isp_version') != 602
            or manifest.get('profile') != 'imx219_1080p_isp_cfg'
            or manifest.get('lookup_frame_interval') != 1):
        raise ValueError('unexpected runtime provenance/profile')
    if set(p.name for p in source.iterdir()) != set(NAMES) | {'manifest.json'}:
        raise ValueError('runtime inventory mismatch')
    for name in (*NAMES, 'manifest.json'):
        path = source / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('regular runtime files required: ' + name)
        if name in NAMES:
            blob = path.read_bytes()
            if hashlib.sha256(blob).hexdigest() != manifest['libraries'].get(name):
                raise ValueError('checksum mismatch: ' + name)
            if blob[:6] != b'\x7fELF\x02\x01' or int.from_bytes(blob[18:20], 'little') != 183:
                raise ValueError('64-bit little-endian ARM ELF required: ' + name)
    return manifest


def install(source, apply=False):
    verify(source)
    if platform.system() != 'Linux' or platform.machine() not in ('aarch64', 'arm64'):
        raise ValueError('target must be ARM64 Linux')
    compatible = Path('/sys/firmware/devicetree/base/compatible').read_bytes().split(b'\0')
    if b'xunlong,orangepi-zero3w' not in compatible or platform.release() != '6.6.98-vendor-sun60iw2':
        raise ValueError('unverified board/kernel; do not install this runtime blindly')
    base = Path('/opt/zelux/camera/isp602')
    for path in (base, *base.parents):
        if path.is_symlink():
            raise ValueError('runtime parent symlink refused: ' + str(path))
    current = base / 'current'
    if current.exists() and not current.is_symlink():
        raise ValueError('current is not a symlink; preserve for review')
    target = base / VERSION
    if target.is_symlink():
        raise ValueError('version target symlink refused')
    if target.exists():
        verify(target)
        if any((target / name).read_bytes() != (source / name).read_bytes()
               for name in (*NAMES, 'manifest.json')):
            raise ValueError('same runtime version has different content')
    print('validated: ARM64 ISP602 / IMX219 1080p; target=' + str(target))
    if not apply:
        print('preview only; no files or services changed; use --apply after safe shutdown')
        return
    if os.geteuid() != 0:
        raise ValueError('installation requires sudo')
    for unit in ('robotd.service', 'zeluxd.service'):
        status = subprocess.run(['systemctl', 'show', unit, '--property=ActiveState', '--value'],
                                check=True, capture_output=True, text=True).stdout.strip()
        if status != 'inactive':
            raise ValueError('stop service and confirm inactive first: ' + unit + ' (' + status + ')')
    base.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        stage = Path(tempfile.mkdtemp(prefix='.isp-install-', dir=base))
        try:
            for name in (*NAMES, 'manifest.json'):
                shutil.copyfile(source / name, stage / name)
                (stage / name).chmod(0o644)
            stage.chmod(0o755)
            verify(stage)
            stage.rename(target)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    previous = os.readlink(current) if current.is_symlink() else None
    stamp = str(time.time_ns())
    record = base / ('before-install-' + stamp + '.json')
    with record.open('x') as stream:
        json.dump({'previous_link': previous, 'installed_link': VERSION,
                   'runtime_directory': str(target)}, stream, indent=2)
        stream.write('\n')
    record.chmod(0o600)
    temporary = base / ('.current-' + stamp)
    try:
        temporary.symlink_to(VERSION, target_is_directory=True)
        os.replace(temporary, current)
    finally:
        if temporary.is_symlink():
            temporary.unlink()
    print('installed; previous_link=' + repr(previous) + '; rollback_record=' + str(record))
    print('No services started; start only zeluxd for camera acceptance, not robotd.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    try:
        if args.verify_only:
            if args.apply:
                raise ValueError('--verify-only cannot be combined with --apply')
            print(json.dumps(verify(args.source), indent=2))
        else:
            install(args.source, args.apply)
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(1, 'ISP installation failed: ' + str(exc) + '\n')
