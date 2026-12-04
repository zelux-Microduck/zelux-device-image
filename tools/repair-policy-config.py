#!/usr/bin/env python3
"""Repair the unsupported image-1.0.0 policy key. No service or motor commands."""
import argparse
import os
from pathlib import Path
import re
import stat
import tempfile
import time
import tomllib


def repaired(text):
    before = tomllib.loads(text)
    policy = before.get('policy', {})
    if 'ground_pick_end_phase' not in policy:
        return text
    if policy['ground_pick_end_phase'] != 0.7:
        raise ValueError('non-factory value; refusing automatic repair')
    active, removed, output = False, 0, []
    for line in text.splitlines(keepends=True):
        if re.match(r'^\s*\[', line):
            active = bool(re.match(r'^\s*\[policy\]\s*(?:#.*)?$', line.rstrip()))
        if active and re.match(r'^\s*ground_pick_end_phase\s*=', line):
            removed += 1
        else:
            output.append(line)
    result = ''.join(output)
    del policy['ground_pick_end_phase']
    if removed != 1 or tomllib.loads(result) != before:
        raise ValueError('unexpected layout or unrelated changes; refusing repair')
    return result


def repair(path, apply=False):
    path = Path(path)
    if path.is_symlink():
        raise ValueError('refusing symlink configuration')
    original = path.read_bytes()
    updated = repaired(original.decode('utf-8')).encode('utf-8')
    if updated == original:
        return 'unchanged: unsupported key absent'
    if not apply:
        return 'preview: remove only policy.ground_pick_end_phase=0.7; use --apply'
    info = path.stat()
    backup = path.with_name(path.name + '.before-policy-repair-' + str(time.time_ns()))
    fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(original)
        stream.flush()
        os.fsync(stream.fileno())
    fd, temporary = tempfile.mkstemp(prefix='.policy-repair-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(updated)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, stat.S_IMODE(info.st_mode))
        if hasattr(os, 'chown'):
            os.chown(temporary, info.st_uid, info.st_gid)
        if path.is_symlink() or path.read_bytes() != original:
            raise ValueError('configuration changed during repair; inspect before retry')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return 'repaired; backup=' + str(backup) + '; no services restarted'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path('/etc/robot/robotd.toml'))
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    print(repair(args.config, args.apply))
