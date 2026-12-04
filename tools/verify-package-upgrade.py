#!/usr/bin/env python3
"""Exercise real packaged component upgrades in an isolated root, with no service/motor IO."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import full_release
import policy_component as policy
import robotd_component as robot


def verify_upgrade(previous, candidate):
    old = full_release.verify_package(previous)
    new = full_release.verify_package(candidate)
    old_runtime = robot.locked(previous / 'robotd', previous / 'components.lock.yaml')
    new_runtime = robot.locked(candidate / 'robotd', candidate / 'components.lock.yaml')
    if (old_runtime['version'] == new_runtime['version'] and
            robot.digest(previous / 'robotd' / robot.MANIFEST) != robot.digest(candidate / 'robotd' / robot.MANIFEST)):
        raise ValueError('upgrade would reuse a robotd version with different content')
    for relative in ['tools/repair-policy-config.py', 'docs/full-release.md', 'docs/board-initialization.md']:
        if not (candidate / relative).is_file():
            raise ValueError('upgrade package missing ' + relative)
    with tempfile.TemporaryDirectory(prefix='zelux-upgrade-') as directory:
        root = Path(directory)
        # Resolve dependencies against this container userland without copying system libraries.
        for name in ['lib', 'lib64']:
            if Path('/' + name).exists():
                link = root / name
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to('/' + name, target_is_directory=True)
        for package in [previous, candidate, candidate]:
            robot.install(package / 'robotd', root, package / 'components.lock.yaml')
            policy.install(package / 'policies', root, package / 'components.lock.yaml', package / 'robotd')
            policy.seed_default(package / 'policies', root, package / 'components.lock.yaml', package / 'robotd')
            if package == previous:
                config = root / 'etc/robot/robotd.toml'
                text = config.read_text() + '\n# operator calibration and wiring must survive upgrade\n'
                text = full_release.set_table_values(text, 'bus', {'port': '/dev/ttyS0', 'protocol': 'feetech-sts'})
                text = full_release.set_table_values(text, 'bus.imu', {'source': 'imu-dxl', 'model': 'qingmu-a1'})
                config.write_text(text)
                preserved_config = config.read_bytes()
                model_link = (root / 'opt/robot/policies/current').readlink()
                old_files = robot.files(root / 'opt/robot/daemon/releases' / old_runtime['version'])
            else:
                assert config.read_bytes() == preserved_config, 'operator config changed during upgrade'
                assert (root / 'opt/robot/policies/current').readlink() == model_link, 'selected models changed'
                assert (root / 'opt/robot/daemon/current').resolve().name == new_runtime['version']
                assert robot.files(root / 'opt/robot/daemon/releases' / old_runtime['version']) == old_files
        before = config.read_bytes()
        command = [sys.executable, str(candidate / 'tools/repair-policy-config.py'), '--config', str(config)]
        subprocess.run(command, check=True)
        assert config.read_bytes() == before, 'repair preview changed config'
        subprocess.run(command + ['--apply'], check=True)
        after = config.read_bytes()
        subprocess.run(command + ['--apply'], check=True)
        assert config.read_bytes() == after, 'repair is not idempotent'
        assert 'ground_pick_end_phase' not in __import__('tomllib').loads(after.decode()).get('policy', {})
        return dict(previous_version=old['version'], previous_image_revision=old.get('image_revision'),
                    candidate_version=new['version'], candidate_image_revision=new.get('image_revision'),
                    previous_robotd=old_runtime['version'], candidate_robotd=new_runtime['version'],
                    config_preserved=True, models_preserved=True, previous_release_preserved=True,
                    repeat_install_passed=True, repair_passed=True, motor_io=False, services_started=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--previous', type=Path, action='append', required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    results = [verify_upgrade(path.resolve(), args.candidate.resolve()) for path in args.previous]
    args.output.write_text(json.dumps(dict(schema='zelux.package-upgrade-check/v1', passed=True,
                                         results=results), indent=2) + '\n')


if __name__ == '__main__':
    main()
