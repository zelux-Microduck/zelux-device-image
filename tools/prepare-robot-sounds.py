#!/usr/bin/env python3
"""Seed an empty robot voice bank; preserve existing and subsequently edited banks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import tomllib


def inventory(bank):
    files = {}
    for path in bank.rglob('*'):
        name = path.relative_to(bank).as_posix()
        if path.is_symlink():
            return None
        if path.is_dir():
            files[name + '/'] = None
        elif path.is_file():
            with path.open('rb') as stream:
                files[name] = hashlib.file_digest(stream, 'sha256').hexdigest()
        else:
            return None
    return files


def prepare(config, sounds, receipt):
    audio = tomllib.loads(config.read_text(encoding='utf8')).get('audio', {})
    bank = Path(audio.get('bank', '/var/lib/robot/sounds'))
    if not bank.is_absolute():
        print(f'Keeping service-relative voice bank {bank}; its location is set by robotd WorkingDirectory')
        return
    if bank.is_symlink() or (bank.is_dir() and any(bank.iterdir())):
        print(f'Preserving existing voice bank {bank}')
        return
    old = bank.stat() if bank.exists() else None
    if old and not stat.S_ISDIR(old.st_mode):
        raise ValueError(f'configured voice bank is not a directory: {bank}')
    bank.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=bank.parent) as work:
        candidate = Path(work) / 'generated'
        subprocess.run([str(sounds), 'ensure-bank', '--dir', str(candidate)], check=True)
        files = inventory(candidate)
        if not files or '.seed' not in files or not any(k.endswith('.wav') for k in files):
            raise ValueError('sound generator returned an incomplete voice bank')
        if old:
            os.chown(candidate, old.st_uid, old.st_gid)
            candidate.chmod(stat.S_IMODE(old.st_mode))
        info = candidate.stat()
        record = dict(path=str(bank), inode=[info.st_dev, info.st_ino], files=files, existed=bool(old))
        receipt.write_text(json.dumps(record), encoding='utf8')
        # POSIX only replaces an empty destination directory. A concurrently added
        # operator file wins, and the receipt binds rollback to this exact inode.
        candidate.rename(bank)


def rollback(receipt):
    if not receipt.exists():
        return
    record = json.loads(receipt.read_text(encoding='utf8'))
    bank = Path(record['path'])
    if not bank.is_dir() or bank.is_symlink():
        return
    info = bank.stat()
    if [info.st_dev, info.st_ino] != record['inode'] or inventory(bank) != record['files']:
        print(f'Preserving voice bank changed after installation: {bank}')
        return
    # Keep new or modified operator files if they arrive during rollback.
    for name, digest in record['files'].items():
        path = bank / name
        if digest and path.is_file() and not path.is_symlink():
            with path.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                    continue
            path.unlink()
    for name in sorted((k for k in record['files'] if k.endswith('/')), key=len, reverse=True):
        path = bank / name
        if path.is_dir() and not path.is_symlink() and not any(path.iterdir()):
            path.rmdir()
    if not record['existed'] and not any(bank.iterdir()):
        bank.rmdir()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    seed = commands.add_parser('prepare')
    seed.add_argument('--config', type=Path, required=True)
    seed.add_argument('--sounds', type=Path, required=True)
    seed.add_argument('--receipt', type=Path, required=True)
    undo = commands.add_parser('rollback')
    undo.add_argument('--receipt', type=Path, required=True)
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.config, args.sounds, args.receipt)
    else:
        rollback(args.receipt)
