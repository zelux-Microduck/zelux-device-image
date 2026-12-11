#!/usr/bin/env python3
"""Maintainer-only full ARM64 release assembly. Never talks to robot hardware."""
import argparse
from email.parser import BytesParser
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import urllib.request
import zipfile

sys.dont_write_bytecode = True
import policy_component as policy
import robotd_component as robot

ROOT = Path(__file__).resolve().parents[1]
SOURCE_NAMES = {'protocol', 'studio', 'device-agent', 'device-drivers', 'fan', 'robotd', 'policies'}
SKILLS = ['sitstand', 'roulade', 'ground_pick', 'kick_left']


def run(*args, **kwargs):
    return subprocess.run([str(x) for x in args], check=True, **kwargs)


def read_sources(path):
    data = json.loads(path.read_text('utf-8'))
    if (data.get('schema') != 'zelux.release-sources/v1' or data.get('target') != 'debian13-arm64'
            or set(data.get('sources', {})) != SOURCE_NAMES
            or any(not re.fullmatch('[0-9a-f]{40}', rev) for rev in data['sources'].values())
            or not re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?', data.get('robotd_version', ''))):
        raise ValueError('release inputs must pin all component source commits and target')
    ort = data.get('onnxruntime', {})
    if (ort.get('version') != '1.23.2' or not re.fullmatch('[0-9a-f]{64}', ort.get('sha256', ''))
            or not ort.get('url', '').startswith('https://files.pythonhosted.org/packages/')
            or not ort['url'].endswith('.whl') or 'aarch64' not in ort['url']):
        raise ValueError('pinned ARM64 ONNX Runtime wheel is required')
    return data


def checkout_sources(data, destination):
    destination.mkdir(parents=True)
    paths = {}
    for name, revision in data['sources'].items():
        path = destination / ('zelux-' + name)
        run('git', 'init', path)
        run('git', '-C', path, 'remote', 'add', 'origin',
            'https://github.com/zelux-Microduck/zelux-' + name + '.git')
        run('git', '-C', path, 'fetch', '--depth=1', 'origin', revision)
        run('git', '-C', path, 'checkout', '--detach', 'FETCH_HEAD')
        actual = subprocess.check_output(['git', '-C', str(path), 'rev-parse', 'HEAD'], text=True).strip()
        if actual != revision:
            raise ValueError('source revision mismatch: ' + name)
        paths[name] = path
    return paths


def write_json(path, data):
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + '\n', encoding='utf-8')


def set_table_values(text, table, values):
    lines = text.rstrip().splitlines(keepends=True)
    # splitlines does not add a newline to the last row.
    lines = [line.rstrip('\r\n') + '\n' for line in lines]
    start, stop = None, len(lines)
    for index, line in enumerate(lines):
        header = line.split('#', 1)[0].strip()
        if header == '[' + table + ']':
            start = index + 1
        elif start is not None and header.startswith('['):
            stop = index
            break
    if start is None:
        lines += ['\n[' + table + ']\n']
        start = stop = len(lines)
    pending = dict(values)
    for index in range(start, stop):
        match = re.match(r'^\s*([A-Za-z_][A-Za-z_0-9]*)\s*=', lines[index])
        if match and match[1] in pending:
            key = match[1]
            lines[index] = f'{key} = {json.dumps(pending.pop(key))}\n'
    lines[stop:stop] = [f'{key} = {json.dumps(value)}\n' for key, value in pending.items()]
    return ''.join(lines)


def policy_template(text, model_root='/opt/robot/policies/current'):
    """Factory preset for the declared HD1910 product; never edit an installed config."""
    before = tomllib.loads(text)
    if before.get('policy', {}).get('skill'):
        raise ValueError('factory template contains custom skills')
    header = re.search(r'(?m)^\[policy\][ \t]*(?:#[^\n]*)?$', text)
    if header is None:
        raise ValueError('factory template must contain [policy]')
    start = header.start()
    end = re.search(r'^\[', text[header.end():], re.MULTILINE)
    stop = header.end() + end.start() if end else len(text)
    values = {'profile': 'hd1910-skills-v1', 'enabled': True, 'mode': 'walk',
              'walk': model_root + '/models/walk/policy.onnx', 'stand': 'none', 'kick_right': 'none',
              'action_scale': 1.0, 'head_lowpass': .5, 'legs_lowpass': .7, 'gain': 200,
              'voltage_adapt': False, 'ground_pick_period': 4.0,
              'ground_pick_action_scale': 1.0, 'ground_pick_gain_ratio': 1.0}
    values.update({name: model_root + '/models/' + name + '/policy.onnx' for name in SKILLS})
    block = '[policy]\n' + ''.join(f'{key} = {json.dumps(value)}\n' for key, value in values.items())
    for name, duration, chain in [('roulade', 1.0, True), ('kick_left', .5, False)]:
        block += ('\n[[policy.skill]]\n' + f'name = "{name}"\npath = {json.dumps(values[name])}\n'
                  + f'duration = {duration}\nchain = {str(chain).lower()}\n'
                  + 'command = [0.0, 0.0, 0.0]\nunwind = [0.0, 0.0, 0.0]\nunwind_s = 0.0\n'
                  + '[policy.skill.params]\naction_scale = 1.0\ngain_ratio = 1.0\n')
    result = text[:start] + block + '\n' + text[stop:]
    for table, values in [('bus', {'protocol': 'feetech-sts'}),
                          ('control', {'hz': 50}), ('safety', {'limp_fall': False})]:
        result = set_table_values(result, table, values)
        before.setdefault(table, {}).update(values)
    after = tomllib.loads(result)
    if {k: v for k, v in before.items() if k != 'policy'} != {k: v for k, v in after.items() if k != 'policy'}:
        raise ValueError('factory policy preset changed wiring, calibration or unrelated settings')
    return result


def build_models(source, output):
    # Execute pinned validation tools in a subprocess, so imports cannot contaminate this tool.
    report = subprocess.check_output([sys.executable, str(source / 'tools/rehearse_skills.py'),
                                      '--root', str(source)], text=True)
    blobs = {'VERSION': (source / 'VERSION').read_bytes(), 'docs/NOTICE': (source / 'docs/NOTICE').read_bytes(),
             'profiles/hd1910-skills-v1.json': (source / 'profiles/hd1910-skills-v1.json').read_bytes(),
             'rehearsal.json': report.encode()}
    for name in ['walk', *SKILLS]:
        for path in (source / 'models' / name).iterdir():
            if path.is_file() and (path.suffix == '.json' or path.name == 'policy.onnx'):
                blobs[path.relative_to(source).as_posix()] = path.read_bytes()
    index = dict(schema='zelux.policy-trial-bundle/v1', version=blobs['VERSION'].decode().strip(),
                 profile='hd1910-skills-v1', runtime_api_min=44, motion_validated=False, skills=SKILLS,
                 files={name: dict(sha256=hashlib.sha256(content).hexdigest(), size=len(content))
                        for name, content in blobs.items()})
    blobs['bundle.json'] = json.dumps(index, sort_keys=True).encode()
    with tarfile.open(output, 'x:gz') as archive:
        for name, content in sorted(blobs.items()):
            item = tarfile.TarInfo(name)
            item.size, item.mode, item.mtime = len(content), 0o644, 0
            archive.addfile(item, io.BytesIO(content))
    policy.inspect(output)


def build_runtime(source, wheel, output, inputs):
    api_source = (source / 'duck-ipc-proto/src/lib.rs').read_text('utf-8')
    api = int(re.search(r'pub const API_VERSION: u32 = (\d+);', api_source)[1])
    env = dict(os.environ, DUCK_REVISION=inputs['sources']['robotd'])
    if not (source / 'zelux-audio-client/Cargo.toml').is_file():
        raise ValueError('robotd release source must support the zeluxd audio socket')
    run('cargo', 'test', '--locked', '-p', 'robotd', '--bin', 'robotd', 'servo_direction_tests', cwd=source, env=env)
    run('cargo', 'build', '--locked', '--release', '-p', 'robotd', '-p', 'robotctl',
        '-p', 'sounds', '-p', 'pet-detect', '--bins', cwd=source, env=env)
    run('cargo', 'build', '--locked', '--release', '-p', 'duck-control', '--example', 'policy-preflight', cwd=source, env=env)
    output.mkdir(parents=True)
    for name in ['bin', 'lib', 'licenses', 'config', 'systemd', 'models']:
        (output / name).mkdir()
    shutil.copyfile(source / 'pet-detect/models/pet_detect.onnx', output / 'models/pet_detect.onnx')
    for name in ['robotd', 'robotctl', 'policy-preflight', 'sounds', 'pet-detect']:
        src = source / 'target/release' / ('examples/' + name if name == 'policy-preflight' else name)
        shutil.copyfile(src, output / 'bin' / name)
        (output / 'bin' / name).chmod(0o755)
    with zipfile.ZipFile(wheel) as archive:
        library = [n for n in archive.namelist() if n.endswith('/libonnxruntime.so.1.23.2')]
        if len(library) != 1:
            raise ValueError('expected the pinned ONNX Runtime C library')
        (output / 'lib/libonnxruntime.so').write_bytes(archive.read(library[0]))
        for name in archive.namelist():
            if name.endswith('/libonnxruntime_providers_shared.so'):
                (output / 'lib/libonnxruntime_providers_shared.so').write_bytes(archive.read(name))
            if not name.endswith('/') and ('/licenses/' in name or name.endswith(('LICENSE', 'ThirdPartyNotices.txt'))):
                (output / 'licenses' / Path(name).name).write_bytes(archive.read(name))
    if not list((output / 'licenses').iterdir()):
        raise ValueError('runtime license notices missing')
    for path in source.glob('LICENSE*'):
        if path.is_file():
            shutil.copyfile(path, output / 'licenses' / ('robotd-' + path.name))
    shutil.copyfile(source / 'robotd/systemd/robotd.service', output / 'systemd/robotd.service')
    (output / 'config/robotd.toml').write_text(policy_template((source / 'deploy/robotd.toml').read_text('utf-8')),
                                             encoding='utf-8', newline='\n')
    write_json(output / robot.MANIFEST, dict(schema=robot.SCHEMA, version=inputs['robotd_version'],
               source='zelux-robotd pinned ARM64 build', source_revision=inputs['sources']['robotd'],
               api_version=api, execution_profiles=['native', 'hd1910-walk-v2', 'hd1910-skills-v1'],
               motion_validated=False, onnxruntime=inputs['onnxruntime'], files=robot.files(output)))
    robot.verify(output)


def verify_full(components):
    lock = components / 'components.lock.yaml'
    runtime = robot.locked(components / 'robotd', lock)
    image = re.search(r'^image:[ \t]*(\d+)\.(\d+)\.', lock.read_text('utf-8'), re.MULTILINE)
    # Historical packages can still be verified and rolled back with this tool.
    required_api = 46 if image and tuple(map(int, image.groups())) < (1, 3) else 47
    if image and tuple(map(int, image.groups())) >= (1, 6):
        required_api = 49
    motion_client = components / 'software/zeluxd/robotd_motion.py'
    if motion_client.is_file():
        # New agents declare the same minimum they negotiate before claiming the driver.
        floor = re.search(r'^MIN_DRIVE_API\s*=\s*(\d+)\s*$', motion_client.read_text('utf-8'), re.M)
        if floor:
            required_api = max(required_api, int(floor[1]))
    if runtime.get('api_version', 0) < required_api:
        raise ValueError(f'standard image requires robotd API{required_api} or newer')
    meta = policy.verified(components / 'policies', lock, components / 'robotd')
    if meta is None or meta['profile'] != 'hd1910-skills-v1':
        raise ValueError('standard release requires all default policies; policies=none is development-only')
    required = ['software/zeluxd/app.py', 'software/web/index.html', 'software/zelux_drivers/__init__.py',
                'software/zelux-fan/fanctl', 'software/requirements.txt']
    if image and tuple(map(int, image.groups())) >= (1, 4):
        required.append('software/zelux-fan/pwm_runtime.py')
    if image and tuple(map(int, image.groups())) >= (1, 5):
        if runtime.get('api_version', 0) < 48:
            raise ValueError('unified audio release requires robotd API48 or newer')
        required += ['software/zeluxd/host_audio.py', 'software/zeluxd/host_audio_ipc.py',
                     'robotd/bin/sounds', 'robotd/bin/pet-detect', 'robotd/models/pet_detect.onnx']
    if any(not (components / name).is_file() for name in required):
        raise ValueError('incomplete runtime software components')
    wheels = components / 'wheels'
    if not wheels.exists():
        wheels = components / 'overlay/opt/zelux/wheels'
    if not list(wheels.glob('*.whl')):
        raise ValueError('standard release requires binary Python dependencies')
    verify_wheels(wheels, components / 'software/requirements.txt')
    template = tomllib.loads((components / 'robotd/config/robotd.toml').read_text('utf-8'))
    _, blobs = policy.inspect(components / 'policies' / policy.BUNDLE)
    for name in ['walk', *SKILLS]:
        expected = '/opt/robot/policies/current/models/' + name + '/policy.onnx'
        if template.get('policy', {}).get(name) != expected or expected.removeprefix('/opt/robot/policies/current/') not in blobs:
            raise ValueError('factory model configuration is not backed by the shipped bundle: ' + name)
    return meta


def verify_wheels(directory, requirements):
    """Reject a partial wheelhouse or wheels for a different interpreter/architecture."""
    normalize = lambda name: re.sub(r'[-_.]+', '-', name).lower()
    expected = {}
    for line in requirements.read_text('utf-8').splitlines():
        line = line.split('#', 1)[0].strip()
        if not line:
            continue
        match = re.fullmatch(r'([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)', line)
        if not match or normalize(match[1]) in expected:
            raise ValueError('standard application requirements must be exact, unique version pins')
        expected[normalize(match[1])] = match[2]
    actual = {}
    for path in directory.glob('*.whl'):
        with zipfile.ZipFile(path) as archive:
            metadata = [n for n in archive.namelist() if n.endswith('.dist-info/METADATA')]
            if len(metadata) != 1:
                raise ValueError('invalid wheel metadata: ' + path.name)
            info = BytesParser().parsebytes(archive.read(metadata[0]))
            tags = archive.read(metadata[0].removesuffix('METADATA') + 'WHEEL').decode()
            if not any(re.fullmatch(r'(py3-none-any|cp(3[0-9]+)-(cp313|abi3)-manylinux[A-Za-z0-9_]*aarch64)', tag)
                       and (tag == 'py3-none-any' or int(tag.split('-')[0][2:]) <= 313)
                       and (tag == 'py3-none-any' or '-abi3-' in tag or tag.startswith('cp313-'))
                       for tag in re.findall(r'^Tag: (.+)$', tags, re.MULTILINE)):
                raise ValueError('wheel is not compatible with Debian13 ARM64 CPython3.13: ' + path.name)
            name = normalize(info['Name'])
            if name in actual:
                raise ValueError('duplicate dependency wheel: ' + name)
            actual[name] = info['Version']
    if not expected or actual != expected:
        raise ValueError('wheelhouse inventory does not match the complete application dependency lock')


def inventory(root):
    result = {}
    for path in sorted(root.rglob('*')):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError('unsupported release payload entry: ' + str(path))
        if path.is_file() and path != root / 'full-release.json':
            result[path.relative_to(root).as_posix()] = robot.digest(path)
    return result


def seal_package(root, provenance):
    verify_full(root)
    data = json.loads(provenance.read_text('utf-8'))
    if data.get('schema') != 'zelux.full-release/v1' or data.get('target') != 'debian13-arm64':
        raise ValueError('full release provenance required')
    data.pop('software_files', None)
    data['files'] = inventory(root)
    write_json(root / 'full-release.json', data)


def verify_package(root):
    data = json.loads((root / 'full-release.json').read_text('utf-8'))
    if data.get('schema') != 'zelux.full-release/v1' or data.get('target') != 'debian13-arm64':
        raise ValueError('full installation package inventory/hash mismatch')
    expected = data.get('files', {})
    actual = inventory(root)
    if expected != actual:
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        changed = sorted(name for name in set(actual) & set(expected) if actual[name] != expected[name])
        raise ValueError(f'full installation package inventory/hash mismatch: '
                         f'missing={missing[:10]}, extra={extra[:10]}, changed={changed[:10]}')
    verify_full(root)
    return data


def build(work, inputs):
    if platform.system() != 'Linux' or platform.machine() not in ('aarch64', 'arm64'):
        raise ValueError('release build requires Linux ARM64; users install binaries, never build them')
    if not work.is_relative_to(ROOT / 'components'):
        raise ValueError('release work directory must be inside the ignored components directory')
    if subprocess.check_output(['git', '-C', str(ROOT), 'status', '--porcelain', '--untracked-files=no'], text=True).strip():
        raise ValueError('commit tracked image changes before creating a provenance-bearing release')
    work.mkdir(parents=True, exist_ok=False)
    sources = checkout_sources(inputs, work / 'sources')
    wheel = work / inputs['onnxruntime']['url'].rsplit('/', 1)[1]
    urllib.request.urlretrieve(inputs['onnxruntime']['url'], wheel)
    if robot.digest(wheel) != inputs['onnxruntime']['sha256']:
        raise ValueError('ONNX Runtime download hash mismatch')
    runtime = work / 'runtime'
    build_runtime(sources['robotd'], wheel, runtime, inputs)
    bundle = work / 'policies.tar.gz'
    build_models(sources['policies'], bundle)
    components = work / 'components'
    env = dict(os.environ, AGENT=str(sources['device-agent']), STUDIO=str(sources['studio']),
               DRIVERS=str(sources['device-drivers']), FAN=str(sources['fan'] / 'fanctl'),
               OUTPUT=str(components), ROBOTD_RELEASE_DIR=str(runtime), ROBOTD_MANIFEST_SHA256=robot.digest(runtime / robot.MANIFEST),
               POLICIES_BUNDLE=str(bundle), POLICIES_SHA256=policy.digest(bundle))
    run('bash', ROOT / 'tools/assemble-components.sh', env=env)
    wheels = components / 'wheels'
    run(sys.executable, '-m', 'pip', 'download', '--only-binary=:all:', '--platform', 'manylinux2014_aarch64',
        '--platform', 'manylinux_2_28_aarch64', '--python-version', '3.13', '--implementation', 'cp',
        '--abi', 'cp313', '--abi', 'abi3', '--abi', 'none', '-r', ROOT / 'release/requirements-runtime.lock', '-d', wheels)
    shutil.copyfile(ROOT / 'release/requirements-runtime.lock', components / 'software/requirements.txt')
    verify_full(components)
    run(sys.executable, ROOT / 'tests/servo_maintenance_e2e.py', '--robotd', runtime / 'bin/robotd',
        env=dict(os.environ, PYTHONPATH=str(components / 'software'), PYTHONDONTWRITEBYTECODE='1',
                 ORT_DYLIB_PATH=str(runtime / 'lib/libonnxruntime.so')))
    # Real C API inference against every shipped model, with no bus access.
    model_root = work / 'preflight-models'
    model_root.mkdir()
    _, blobs = policy.inspect(bundle)
    for name, content in blobs.items():
        path = model_root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    preflight = work / 'preflight.toml'
    preflight.write_text(policy_template((sources['robotd'] / 'deploy/robotd.toml').read_text('utf-8'), str(model_root)), encoding='utf-8')
    with (work / 'preflight.json').open('w', encoding='utf-8') as log:
        run(runtime / 'bin/policy-preflight', preflight,
            env=dict(os.environ, ORT_DYLIB_PATH=str(runtime / 'lib/libonnxruntime.so')),
            stdout=log)
    marker = dict(schema='zelux.full-release/v1', version=(ROOT / 'VERSION').read_text().strip(),
                  target=inputs['target'], robot_family='hd1910', network='system-packages-only',
                  sources=inputs, image_revision=subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(),
                  motion_validated=False, software_files=robot.files(components))
    write_json(components / 'full-release.json', marker)
    artifacts = work / 'artifacts'
    artifacts.mkdir()
    run('bash', ROOT / 'install.sh', '--pack', cwd=artifacts,
        env=dict(os.environ, ZELUX_COMPONENT_ROOT=str(components), ZELUX_STANDARD_RELEASE='1'))
    shutil.copyfile(components / 'components.lock.yaml', artifacts / 'components.lock.yaml')
    package = next(artifacts.glob('zelux-duck-*-arm64.tar.gz'))
    with tarfile.open(package, 'r:gz') as archive:
        names = [name for name in archive.getnames() if name.count('/') == 1 and name.endswith('/full-release.json')]
        if len(names) != 1:
            raise ValueError('sealed package manifest missing')
        (artifacts / 'full-release.json').write_bytes(archive.extractfile(names[0]).read())
    shutil.copyfile(work / 'preflight.json', artifacts / 'preflight.json')
    return artifacts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sources', type=Path, default=ROOT / 'release/sources.lock.json')
    parser.add_argument('--work', type=Path, default=ROOT / 'components/release-build')
    parser.add_argument('--verify', type=Path)
    parser.add_argument('--verify-package', type=Path)
    parser.add_argument('--seal-package', type=Path)
    parser.add_argument('--provenance', type=Path)
    args = parser.parse_args()
    if args.verify_package:
        verify_package(args.verify_package)
    elif args.seal_package:
        if not args.provenance:
            parser.error('--seal-package requires --provenance')
        seal_package(args.seal_package, args.provenance)
    elif args.verify:
        verify_full(args.verify)
    else:
        print(build(args.work.resolve(), read_sources(args.sources)))


if __name__ == '__main__':
    main()
