"""Pinned optional model candidates. Installation never selects a policy or starts a service."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile
import sys

sys.dont_write_bytecode = True

MANIFEST = 'policy-component.json'
BUNDLE = 'policy-bundle.tar.gz'
SCHEMA = 'zelux.policy-component/v1'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lock_values(path):
    return {k: v.strip() for line in path.read_text('utf-8').splitlines()
            if ':' in line and not line.startswith('#') for k, v in [line.split(':', 1)]}


def inspect(bundle):
    if bundle.is_symlink() or bundle.stat().st_size > 64 * 1024 * 1024:
        raise ValueError('invalid policy bundle file')
    blobs = {}
    with tarfile.open(bundle, 'r:gz') as archive:
        total = 0
        for item in archive:
            if len(blobs) >= 256:
                raise ValueError('too many policy archive members')
            name = item.name
            path = PurePosixPath(name)
            if (not item.isfile() or path.is_absolute() or '..' in path.parts
                    or str(path) != name or '\\' in name or ':' in name or name in blobs
                    or item.size > 64 * 1024 * 1024):
                raise ValueError('unsafe policy archive member: ' + name)
            total += item.size
            if total > 128 * 1024 * 1024:
                raise ValueError('oversized policy archive')
            blobs[name] = archive.extractfile(item).read()
    data = json.loads(blobs.get('bundle.json', b'{}'))
    if (data.get('schema') != 'zelux.policy-trial-bundle/v1'
            or not re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?', data.get('version', ''))
            or data.get('motion_validated') is not False
            or (data.get('profile'), data.get('runtime_api_min')) not in
                [('hd1910-walk-v2', 42), ('hd1910-skills-v1', 44)]):
        raise ValueError('unsupported policy candidate contract')
    entries = data.get('files', {})
    if set(blobs) != set(entries) | {'bundle.json'}:
        raise ValueError('policy archive inventory mismatch')
    for name, entry in entries.items():
        if (entry.get('sha256') != hashlib.sha256(blobs[name]).hexdigest()
                or entry.get('size') != len(blobs[name])):
            raise ValueError('policy archive hash/size mismatch: ' + name)
    if data['profile'] == 'hd1910-skills-v1':
        return inspect_skills(data, blobs)
    required = ['models/walk/policy.onnx', 'models/walk/deployment-execution.json',
                'profiles/hd1910-walk-v2.json', 'NOTICE']
    if any(name not in blobs for name in required):
        raise ValueError('missing required policy candidate files')
    profile = json.loads(blobs['profiles/hd1910-walk-v2.json'])
    execution = json.loads(blobs['models/walk/deployment-execution.json'])
    model_sha = hashlib.sha256(blobs['models/walk/policy.onnx']).hexdigest()
    if (profile.get('id') != data['profile'] or profile.get('runtime_api_min') != 42
            or profile.get('model_sha256') != model_sha
            or execution.get('model_sha256') != model_sha
            or any(profile.get(k) != value or execution.get(k) != value
                   for k, value in [('action_scale', 1), ('head_lowpass', .5), ('legs_lowpass', .7)])):
        raise ValueError('policy execution contract mismatch')
    return data, blobs


def inspect_skills(data, blobs):
    """Validate the full set, not just the presence of five ONNX filenames."""
    skills = ['sitstand', 'roulade', 'ground_pick', 'kick_left']
    if data.get('skills') != skills or not blobs.get('docs/NOTICE'):
        raise ValueError('full skills bundle and model notices are required')
    profile = json.loads(blobs.get('profiles/hd1910-skills-v1.json', b'{}'))
    if profile.get('id') != data['profile'] or profile.get('runtime_api_min') != 44:
        raise ValueError('skills profile capability mismatch')
    for name in ['walk', *skills]:
        prefix = 'models/' + name + '/'
        model = blobs.get(prefix + 'policy.onnx')
        manifest = json.loads(blobs.get(prefix + 'manifest.json', b'{}'))
        contract = json.loads(blobs.get(prefix + 'deployment-contract.json', b'{}'))
        sha = hashlib.sha256(model or b'').hexdigest()
        if (not model or sha != profile.get('models', {}).get(name)
                or sha != manifest.get('onnx_sha256')
                or manifest.get('teacher_only') or contract.get('teacher_only')
                or contract.get('input_dim') != 61 or contract.get('output_dim') != 14
                or not contract.get('task') or contract.get('task') != manifest.get('task')):
            raise ValueError('skills model contract/hash mismatch: ' + name)
    execution = json.loads(blobs.get('models/walk/deployment-execution.json', b'{}'))
    if (execution.get('model_sha256') != profile['models']['walk']
            or any(execution.get(k) != v for k, v in
                   [('action_scale', 1), ('head_lowpass', .5), ('legs_lowpass', .7)])):
        raise ValueError('skills execution contract mismatch')
    return data, blobs


def assemble(bundle, expected, output, lock):
    if not re.fullmatch('[0-9a-f]{64}', expected) or digest(bundle) != expected:
        raise ValueError('trusted policy archive SHA-256 mismatch')
    data, _ = inspect(bundle)
    if output.exists():
        raise ValueError('policy output already exists')
    output.mkdir(parents=True)
    shutil.copyfile(bundle, output / BUNDLE)
    manifest = dict(schema=SCHEMA, version=data['version'], profile=data['profile'],
                    runtime_api_min=data['runtime_api_min'], archive_sha256=expected,
                    motion_validated=False)
    (output / MANIFEST).write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n', encoding='utf-8')
    lines = [line for line in lock.read_text('utf-8').splitlines()
             if not line.startswith(('policies:', 'policies_manifest_sha256:'))]
    lines += ['policies: ' + data['version'], 'policies_manifest_sha256: ' + digest(output / MANIFEST)]
    lock.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')


def verified(source, lock, robotd):
    values = lock_values(lock)
    wanted = values.get('policies', 'none')
    if wanted == 'none':
        if source.exists() or values.get('policies_manifest_sha256'):
            raise ValueError('unlocked policy component present')
        return None
    if source.is_symlink() or any(p.is_symlink() for p in source.iterdir()):
        raise ValueError('policy component symlink refused')
    if {p.name for p in source.iterdir()} != {MANIFEST, BUNDLE}:
        raise ValueError('unexpected policy component contents')
    if digest(source / MANIFEST) != values.get('policies_manifest_sha256'):
        raise ValueError('policy manifest is not pinned')
    meta = json.loads((source / MANIFEST).read_text('utf-8'))
    data, _ = inspect(source / BUNDLE)
    if meta != dict(schema=SCHEMA, version=wanted, profile=data['profile'],
                    runtime_api_min=data['runtime_api_min'], archive_sha256=digest(source / BUNDLE),
                    motion_validated=False) or data['version'] != wanted:
        raise ValueError('policy component contract/hash mismatch')
    # Explicit capability, not just a version comparison or a guessed filename.
    import robotd_component
    runtime = robotd_component.locked(robotd, lock)
    if (data['profile'] not in runtime.get('execution_profiles', [])
            or runtime.get('api_version', 0) < data['runtime_api_min']):
        raise ValueError('robotd lacks required execution profile/API capability')
    return meta


def install(source, root, lock, robotd):
    meta = verified(source, lock, robotd)
    if meta is None:
        return
    _, blobs = inspect(source / BUNDLE)
    candidates = root / 'opt/robot/policies/candidates'
    for path in [candidates, *candidates.parents]:
        if path.is_symlink():
            raise ValueError('candidate installation symlink refused')
        if path == root:
            break
    candidates.mkdir(parents=True, exist_ok=True)
    name = meta['version'] + '-' + meta['profile'] + '-' + meta['archive_sha256'][:12]
    target = candidates / name
    if target.exists() or target.is_symlink():
        if target.is_symlink() or any(p.is_symlink() for p in target.rglob('*')):
            raise ValueError('existing candidate symlink refused')
        actual = {p.relative_to(target).as_posix(): p.read_bytes() for p in target.rglob('*') if p.is_file()}
        if actual != blobs:
            raise ValueError('existing candidate has different contents')
        return
    stage = Path(tempfile.mkdtemp(prefix='.policy-', dir=candidates))
    try:
        for name, content in blobs.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            path.chmod(0o644)
        stage.rename(target)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    print('Policy candidate installed, NOT selected or enabled: ' + str(target))


def seed_default(source, root, lock, robotd):
    """Only seed an empty factory installation; never switch an existing model set."""
    meta = verified(source, lock, robotd)
    if meta is None or meta['profile'] != 'hd1910-skills-v1':
        raise ValueError('standard installation requires the full skills component')
    base = root / 'opt/robot/policies'
    current = base / 'current'
    if current.exists() or current.is_symlink():
        return False
    # install() validates the parent chain and refuses links before writing anything.
    install(source, root, lock, robotd)
    name = meta['version'] + '-' + meta['profile'] + '-' + meta['archive_sha256'][:12]
    # Exclusive symlink creation: do not overwrite a model selected concurrently.
    current.symlink_to('candidates/' + name, target_is_directory=True)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('op', choices=['assemble', 'verify', 'install'])
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--lock', type=Path, required=True)
    parser.add_argument('--sha256')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--robotd', type=Path)
    parser.add_argument('--root', type=Path)
    parser.add_argument('--seed-default', action='store_true')
    args = parser.parse_args()
    if args.op == 'assemble':
        if not args.sha256 or not args.output:
            parser.error('assemble requires --sha256 and --output')
        assemble(args.source, args.sha256, args.output, args.lock)
    else:
        if not args.robotd:
            parser.error('verification requires --robotd capability manifest')
        if args.op == 'install':
            if not args.root:
                parser.error('install requires --root')
            install(args.source, args.root, args.lock, args.robotd)
            if args.seed_default:
                seed_default(args.source, args.root, args.lock, args.robotd)
        else:
            verified(args.source, args.lock, args.robotd)


if __name__ == '__main__':
    main()
