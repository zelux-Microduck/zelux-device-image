"""Full release fixtures: binary headers are not executed; no hardware access."""
import copy
import hashlib
import io
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import full_release as release
import policy_component as policy
import robotd_component as robot
from test_robotd_integration import fixture


def skills_archive(path, change=None):
    blobs = {'docs/NOTICE': b'model licensing notice'}
    models = {}
    for name in ['walk', *release.SKILLS]:
        prefix = 'models/' + name + '/'
        blobs[prefix + 'policy.onnx'] = (name + ' test weights').encode()
        sha = hashlib.sha256(blobs[prefix + 'policy.onnx']).hexdigest()
        models[name] = sha
        blobs[prefix + 'manifest.json'] = json.dumps(dict(onnx_sha256=sha, task=name)).encode()
        blobs[prefix + 'deployment-contract.json'] = json.dumps(dict(task=name, input_dim=61, output_dim=14)).encode()
    blobs['models/walk/deployment-execution.json'] = json.dumps(dict(model_sha256=models['walk'],
                action_scale=1, head_lowpass=.5, legs_lowpass=.7)).encode()
    blobs['profiles/hd1910-skills-v1.json'] = json.dumps(dict(id='hd1910-skills-v1', runtime_api_min=44, models=models)).encode()
    if change:
        change(blobs)
    index = dict(schema='zelux.policy-trial-bundle/v1', version='0.1.0', profile='hd1910-skills-v1',
                 runtime_api_min=44, skills=release.SKILLS, motion_validated=False,
                 files={name: dict(sha256=hashlib.sha256(content).hexdigest(), size=len(content))
                        for name, content in blobs.items()})
    blobs['bundle.json'] = json.dumps(index).encode()
    with tarfile.open(path, 'w:gz') as archive:
        for name, content in blobs.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.components = self.base / 'components'
        self.components.mkdir()
        self.runtime = self.components / 'robotd'
        fixture(self.runtime)
        self.template = ('# [policy] and [bus] are mentioned before their actual tables.\n'
                         '[bus]\nport="/dev/ttyS0"\n[bus.feetech]\ndirections=[1,-1]\n'
                         '[bus.imu]\nsource="ipc"\n[policy]\nenabled=true\n'
                         '[safety]\nlimp_fall=true\n[control]\nhz=50\n')
        (self.runtime / 'config/robotd.toml').write_text(release.policy_template(self.template))
        meta = json.loads((self.runtime / robot.MANIFEST).read_text())
        meta.update(api_version=47, execution_profiles=['hd1910-skills-v1'], files=robot.files(self.runtime))
        (self.runtime / robot.MANIFEST).write_text(json.dumps(meta))
        self.lock = self.components / 'components.lock.yaml'
        self.lock.write_text('robotd: 1.2.3\nrobotd_manifest_sha256: ' + robot.digest(self.runtime / robot.MANIFEST) + '\npolicies: none\n')
        self.bundle = self.base / 'models.tar.gz'
        skills_archive(self.bundle)
        policy.assemble(self.bundle, policy.digest(self.bundle), self.components / 'policies', self.lock)
        for name in ['software/zeluxd/app.py', 'software/web/index.html', 'software/zelux_drivers/__init__.py',
                     'software/zelux-fan/fanctl', 'software/requirements.txt']:
            path = self.components / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('fixture')
        (self.components / 'software/requirements.txt').write_text('fastapi==0.165.0\n')
        self.wheel = self.components / 'wheels/fastapi-0.165.0-py3-none-any.whl'
        self.wheel.parent.mkdir()
        self.make_wheel()

    def make_wheel(self, tag='py3-none-any'):
        with zipfile.ZipFile(self.wheel, 'w') as archive:
            archive.writestr('fastapi-0.165.0.dist-info/METADATA', 'Name: fastapi\nVersion: 0.165.0\n')
            archive.writestr('fastapi-0.165.0.dist-info/WHEEL', 'Wheel-Version: 1.0\nTag: ' + tag + '\n')

    def test_source_lock_rejects_mutable_refs_missing_components_and_untrusted_runtime(self):
        data = release.read_sources(ROOT / 'release/sources.lock.json')
        for mutate in [lambda d: d['sources'].update(robotd='main'),
                       lambda d: d['sources'].pop('policies'),
                       lambda d: d['onnxruntime'].update(url='http://example.invalid/runtime.whl')]:
            candidate = copy.deepcopy(data)
            mutate(candidate)
            path = self.base / 'bad.json'
            path.write_text(json.dumps(candidate))
            with self.assertRaises(ValueError):
                release.read_sources(path)

    def test_older_image_can_verify_api46_but_new_image_requires_profiles(self):
        manifest = self.runtime / robot.MANIFEST
        old_hash = robot.digest(manifest)
        data = json.loads(manifest.read_text())
        data['api_version'] = 46
        manifest.write_text(json.dumps(data))
        lock = self.lock.read_text().replace(old_hash, robot.digest(manifest))
        self.lock.write_text('image: 1.2.2\n' + lock)
        release.verify_full(self.components)
        self.lock.write_text('image: 1.3.0\n' + lock)
        with self.assertRaisesRegex(ValueError, 'API47'):
            release.verify_full(self.components)

    def test_full_release_requires_models_and_wheels(self):
        self.assertEqual(release.verify_full(self.components)['profile'], 'hd1910-skills-v1')
        self.wheel.unlink()
        with self.assertRaisesRegex(ValueError, 'dependencies'):
            release.verify_full(self.components)
        self.make_wheel()
        self.lock.write_text(self.lock.read_text().replace('policies: 0.1.0', 'policies: none'))
        with self.assertRaises(ValueError):
            release.verify_full(self.components)

    def test_driving_agent_minimum_api_is_enforced_for_the_bundled_runtime(self):
        (self.components / 'software/zeluxd/robotd_motion.py').write_text('MIN_DRIVE_API = 48\n')
        with self.assertRaisesRegex(ValueError, 'API48'):
            release.verify_full(self.components)
        manifest = self.runtime / robot.MANIFEST
        old_hash = robot.digest(manifest)
        data = json.loads(manifest.read_text())
        data['api_version'] = 48
        manifest.write_text(json.dumps(data))
        self.lock.write_text(self.lock.read_text().replace(old_hash, robot.digest(manifest)))
        release.verify_full(self.components)
        self.lock.write_text('image: 1.6.0-rc.1\n' + self.lock.read_text())
        with self.assertRaisesRegex(ValueError, 'API49'):
            release.verify_full(self.components)

    def test_fan_probe_is_required_from_image_1_4(self):
        original = self.lock.read_text()
        self.lock.write_text('image: 1.3.3\n' + original)
        release.verify_full(self.components)
        self.lock.write_text('image: 1.4.0\n' + original)
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            release.verify_full(self.components)
        (self.components / 'software/zelux-fan/pwm_runtime.py').write_text('# fixture')
        release.verify_full(self.components)

    def test_template_sets_all_models_but_preserves_wiring_and_calibration(self):
        config = tomllib.loads(release.policy_template(self.template))
        before = tomllib.loads(self.template)
        self.assertEqual(config['bus']['port'], before['bus']['port'])
        self.assertEqual(config['bus']['imu'], before['bus']['imu'])
        self.assertEqual(config['bus']['feetech'], before['bus']['feetech'])
        self.assertEqual(config['bus']['protocol'], 'feetech-sts')
        self.assertFalse(config['safety']['limp_fall'])
        self.assertEqual(config['policy']['profile'], 'hd1910-skills-v1')
        self.assertNotIn('ground_pick_end_phase', config['policy'])
        for name in ['walk', *release.SKILLS]:
            self.assertEqual(config['policy'][name], '/opt/robot/policies/current/models/' + name + '/policy.onnx')
        self.assertEqual(config['policy']['stand'], 'none')
        self.assertEqual(config['policy']['kick_right'], 'none')
        with self.assertRaisesRegex(ValueError, 'custom skills'):
            release.policy_template(self.template + '\n[[policy.skill]]\nname="custom"\n')

    def test_unified_image_requires_matching_audio_clients_and_pet_model(self):
        self.lock.write_text(self.lock.read_text() + 'image: 1.5.0\n')
        runtime = json.loads((self.runtime / robot.MANIFEST).read_text())
        old_sha = robot.digest(self.runtime / robot.MANIFEST)
        runtime['api_version'] = 48
        for name in ['bin/sounds', 'bin/pet-detect']:
            shutil.copyfile(self.runtime / 'bin/robotd', self.runtime / name)
        (self.runtime / 'models').mkdir()
        (self.runtime / 'models/pet_detect.onnx').write_bytes(b'pet-classifier')
        runtime['files'] = robot.files(self.runtime)
        (self.runtime / robot.MANIFEST).write_text(json.dumps(runtime))
        self.lock.write_text(self.lock.read_text().replace(old_sha, robot.digest(self.runtime / robot.MANIFEST)))
        for name in ['software/zelux-fan/pwm_runtime.py', 'software/zeluxd/host_audio.py', 'software/zeluxd/host_audio_ipc.py']:
            (self.components / name).write_text('# fixture')
        release.verify_full(self.components)
        (self.components / 'software/zeluxd/host_audio_ipc.py').unlink()
        with self.assertRaisesRegex(ValueError, 'incomplete runtime'):
            release.verify_full(self.components)

    def test_archive_inventory_is_not_enough_to_accept_wrong_model_contract(self):
        skills_archive(self.bundle, lambda blobs: blobs.update({'models/walk/deployment-contract.json': b'{"task":"walk","input_dim":1,"output_dim":14}'}))
        with self.assertRaisesRegex(ValueError, 'contract/hash'):
            policy.inspect(self.bundle)

    def test_full_inventory_rejects_tampering_missing_and_added_files(self):
        provenance = self.base / 'provenance.json'
        provenance.write_text(json.dumps(dict(schema='zelux.full-release/v1', target='debian13-arm64')))
        release.seal_package(self.components, provenance)
        release.verify_package(self.components)
        path = self.components / 'software/zeluxd/app.py'
        original = path.read_bytes()
        path.write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'inventory/hash'):
            release.verify_package(self.components)
        path.write_bytes(original)
        path.unlink()
        with self.assertRaises(ValueError):
            release.verify_package(self.components)
        path.write_bytes(original)
        (self.components / 'unexpected').write_text('extra')
        with self.assertRaises(ValueError):
            release.verify_package(self.components)

    @unittest.skipIf(os.name == 'nt', 'symlink fixtures require Linux')
    def test_empty_install_seeds_models_without_processes_and_never_switches_existing_set(self):
        root = self.base / 'root'
        with patch.object(subprocess, 'run', side_effect=AssertionError('no process or motion allowed')):
            self.assertTrue(policy.seed_default(self.components / 'policies', root, self.lock, self.runtime))
            current = root / 'opt/robot/policies/current'
            self.assertTrue((current / 'models/walk/policy.onnx').is_file())
            self.assertFalse(policy.seed_default(self.components / 'policies', root, self.lock, self.runtime))
            current.unlink()
            current.symlink_to('custom-user-selection')
            self.assertFalse(policy.seed_default(self.components / 'policies', root, self.lock, self.runtime))
            self.assertEqual(os.readlink(current), 'custom-user-selection')

    def test_build_is_not_allowed_on_non_arm_host(self):
        with patch.object(release.platform, 'machine', return_value='x86_64'):
            with self.assertRaisesRegex(ValueError, 'Linux ARM64'):
                release.build(self.base / 'work', {})

    def test_release_smoke_keeps_import_side_effects_outside_the_sealed_package(self):
        workflow = (ROOT / '.github/workflows/release.yml').read_text('utf-8')
        self.assertIn('-e PYTHONDONTWRITEBYTECODE=1', workflow)
        self.assertIn('-e ZELUX_STATE=/tmp/zelux-smoke-state', workflow)

    @unittest.skipIf(os.name == 'nt', 'isolated upgrade roots use native Linux symlinks')
    def test_upgrade_checker_preserves_installed_config_and_models(self):
        import importlib.util
        import shutil
        spec = importlib.util.spec_from_file_location('upgrade_check', ROOT / 'tools/verify-package-upgrade.py')
        upgrade = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(upgrade)
        for relative in ['tools/repair-policy-config.py', 'docs/full-release.md', 'docs/board-initialization.md']:
            path = self.components / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, path)
        provenance = self.base / 'provenance.json'
        provenance.write_text(json.dumps(dict(schema='zelux.full-release/v1', target='debian13-arm64', version='1.0.0')))
        release.seal_package(self.components, provenance)
        previous = self.base / 'previous'
        shutil.copytree(self.components, previous)
        config = self.runtime / 'config/robotd.toml'
        config.write_text(config.read_text() + '\n# fixed factory template\n')
        meta = json.loads((self.runtime / robot.MANIFEST).read_text())
        meta['files'] = robot.files(self.runtime)
        (self.runtime / robot.MANIFEST).write_text(json.dumps(meta))
        self.lock.write_text(self.lock.read_text().replace(robot.digest(previous / 'robotd' / robot.MANIFEST),
                                                        robot.digest(self.runtime / robot.MANIFEST)))
        release.seal_package(self.components, provenance)
        with self.assertRaisesRegex(ValueError, 'reuse a robotd version'):
            upgrade.verify_upgrade(previous, self.components)
        meta['version'] = '1.2.4'
        (self.runtime / robot.MANIFEST).write_text(json.dumps(meta))
        self.lock.write_text('robotd: 1.2.4\nrobotd_manifest_sha256: ' + robot.digest(self.runtime / robot.MANIFEST) +
                             '\npolicies: 0.1.0\npolicies_manifest_sha256: ' + policy.digest(self.components / 'policies' / policy.MANIFEST) + '\n')
        release.seal_package(self.components, provenance)
        with patch.object(robot, 'check_runtime'):
            result = upgrade.verify_upgrade(previous, self.components)
        self.assertTrue(result['repeat_install_passed'])
        self.assertTrue(result['config_preserved'])
        self.assertTrue(result['models_preserved'])

    def test_full_pack_round_trip_and_standard_pack_refuses_missing_provenance(self):
        from test_offline_package import BASH
        if not BASH:
            self.skipTest('bash required')
        env = dict(os.environ, ZELUX_COMPONENT_ROOT=str(self.components), ZELUX_PYTHON=sys.executable)
        result = subprocess.run([BASH, str(ROOT / 'install.sh'), '--pack'], cwd=self.base,
                                env=env, capture_output=True)
        self.assertNotEqual(result.returncode, 0, 'development inputs cannot produce a standard package')
        units = self.components / 'software/systemd'
        units.mkdir()
        (units / 'zeluxd.service').write_text('[Service]\n')
        provenance = self.components / 'full-release.json'
        provenance.write_text(json.dumps(dict(schema='zelux.full-release/v1', target='debian13-arm64')))
        subprocess.run([BASH, str(ROOT / 'install.sh'), '--pack'], cwd=self.base,
                       env=env, check=True, capture_output=True)
        package = next(self.base.glob('zelux-duck-*-arm64.tar.gz'))
        destination = self.base / 'extracted'
        destination.mkdir()
        with tarfile.open(package) as archive:
            # This is the fixture produced by our packer, not an arbitrary input archive.
            archive.extractall(destination, filter='data')
        root = next(destination.iterdir())
        subprocess.run([sys.executable, str(root / 'tools/full_release.py'), '--verify-package', str(root)], check=True)
        subprocess.run([sys.executable, str(root / 'tools/full_release.py'), '--verify-package', str(root)], check=True)
        self.assertTrue((root / 'overlay/opt/zelux/wheels' / self.wheel.name).is_file())
        self.assertFalse((root / 'DEVELOPMENT-PACKAGE.txt').exists())
        self.assertFalse(list((root / 'tools').glob('__pycache__')))

    def test_partial_and_wrong_architecture_dependencies_cannot_be_released(self):
        self.make_wheel('cp313-cp313-win_amd64')
        with self.assertRaisesRegex(ValueError, 'compatible'):
            release.verify_full(self.components)
        self.make_wheel()
        (self.components / 'software/requirements.txt').write_text('fastapi==0.165.0\nmissing==1.0.0\n')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            release.verify_full(self.components)


if __name__ == '__main__':
    unittest.main()
