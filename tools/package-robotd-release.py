#!/usr/bin/env python3
"""Package already cross-built robotd binaries with a SHA-pinned native ORT wheel.

Does not download, compile, install Python packages or execute target code.
"""
import argparse
import json
import re
import tomllib
import shutil
import tarfile
import tempfile
import zipfile
from pathlib import Path
import robotd_component as component


def build_component(args, destination):
    if component.digest(args.runtime_wheel) != args.runtime_sha256:
        raise ValueError('ONNX Runtime wheel SHA-256 mismatch')
    if 'aarch64' not in args.runtime_wheel.name:
        raise ValueError('ONNX Runtime wheel must be aarch64')
    binary_dir = args.target / 'aarch64-unknown-linux-gnu/release'
    for name in ('robotd', 'robotctl', 'sounds', 'pet-detect', 'examples/policy-preflight'):
        component.elf(binary_dir / name)
    if not (args.source / 'zelux-audio-client/Cargo.toml').is_file():
        raise ValueError('robotd source does not include the unified audio client')
    model = args.source / 'pet-detect/models/pet_detect.onnx'
    if not model.is_file() or not model.stat().st_size:
        raise ValueError('missing pet classifier')
    metadata = tomllib.loads((args.source / 'Cargo.toml').read_text('utf8'))
    ort = metadata['workspace']['metadata']['onnxruntime']
    version_fields = args.runtime_wheel.name.split('-')
    runtime = version_fields[1] if len(version_fields) > 1 else ''
    if not re.fullmatch(r'\d+\.\d+\.\d+', runtime) or not args.runtime_wheel.name.startswith('onnxruntime-'):
        raise ValueError('invalid pinned ONNX runtime wheel version')
    if tuple(map(int, runtime.split('.'))) < tuple(map(int, ort['floor'].split('.'))):
        raise ValueError('pinned ONNX runtime wheel is below robotd ABI floor')
    api = int(re.search(r'pub const API_VERSION: u32 = (\d+);',
                        (args.source / 'duck-ipc-proto/src/lib.rs').read_text('utf8'))[1])
    destination.mkdir(parents=True)
    for folder in ('bin', 'lib', 'systemd', 'config', 'licenses', 'models'):
        (destination / folder).mkdir()
    for name in ('robotd', 'robotctl', 'sounds', 'pet-detect', 'examples/policy-preflight'):
        shutil.copy2(binary_dir / name, destination / 'bin' / Path(name).name)
    shutil.copy2(model, destination / 'models/pet_detect.onnx')
    shutil.copy2(args.source / 'robotd/systemd/robotd.service', destination / 'systemd/robotd.service')
    shutil.copy2(args.config, destination / 'config/robotd.toml')
    with zipfile.ZipFile(args.runtime_wheel) as wheel:
        libraries = []
        for name in wheel.namelist():
            base = name.rsplit('/', 1)[-1]
            # Explicit allowlist, no archive paths are used as output paths.
            if name.startswith('onnxruntime/capi/') and base.startswith('libonnxruntime') and '.so' in base:
                data = wheel.read(name)
                dest = destination / 'lib' / base
                dest.write_bytes(data)
                component.elf(dest)
                if base == 'libonnxruntime.so.' + runtime:
                    shutil.copy2(dest, destination / 'lib/libonnxruntime.so')
                    shutil.copy2(dest, destination / 'lib/libonnxruntime.so.1')
                libraries.append(base)
            elif base in ('LICENSE', 'LICENSE.txt', 'ThirdPartyNotices.txt'):
                (destination / 'licenses' / ('onnxruntime-' + base)).write_bytes(wheel.read(name))
    if not (destination / 'lib/libonnxruntime.so').is_file() or not any((destination / 'licenses').iterdir()):
        raise ValueError('pinned wheel is missing its versioned runtime or license notices')
    for path in args.source.glob('LICENSE*'):
        if path.is_file():
            shutil.copy2(path, destination / 'licenses' / ('robotd-' + path.name))
    provenance = dict(version=runtime, wheel=args.runtime_wheel.name,
                      sha256=args.runtime_sha256, url=args.runtime_url, libraries=libraries)
    (destination / 'onnxruntime-provenance.json').write_text(json.dumps(provenance, indent=2) + '\n')
    manifest = dict(schema=component.SCHEMA, version=args.version,
                    source=args.origin, source_revision=args.revision, api_version=api,
                    execution_profiles=['native', 'hd1910-walk-v2', 'hd1910-skills-v1'],
                    motion_validated=False, onnxruntime=provenance, files=component.files(destination))
    (destination / component.MANIFEST).write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')
    component.verify(destination)


def package(args):
    archive = args.output.with_name(args.output.name + '.tar.gz')
    if args.output.exists() or archive.exists():
        raise ValueError('output exists; choose a new release directory')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        candidate = Path(temp) / args.output.name
        build_component(args, candidate)
        packed = Path(temp) / archive.name
        with tarfile.open(packed, 'w:gz') as tar:
            tar.add(candidate, arcname=candidate.name)
        candidate.rename(args.output)
        packed.rename(archive)
    print(json.dumps(dict(directory=str(args.output), archive=str(archive),
        archive_sha256=component.digest(archive), manifest_sha256=component.digest(args.output / component.MANIFEST)), indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'target', 'output', 'config', 'runtime-wheel'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('version', 'revision', 'origin', 'runtime-sha256', 'runtime-url'):
        parser.add_argument('--' + name, required=True)
    package(parser.parse_args())
