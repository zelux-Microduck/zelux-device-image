"""Host-only model packaging: no daemon or hardware operations."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import policy_component as policy
import robotd_component as robot
from test_robotd_integration import fixture


def archive(path, extra=None):
    model = b'offline packaging test, not an ONNX model'
    sha = hashlib.sha256(model).hexdigest()
    execution = dict(model_sha256=sha, action_scale=1, head_lowpass=.5, legs_lowpass=.7)
    blobs = {'models/walk/policy.onnx': model, 'NOTICE': b'test licensing notice',
             'models/walk/deployment-execution.json': json.dumps(execution).encode(),
             'profiles/hd1910-walk-v2.json': json.dumps(dict(execution, id='hd1910-walk-v2', runtime_api_min=42)).encode()}
    index = dict(schema='zelux.policy-trial-bundle/v1', version='0.1.0',
                 profile='hd1910-walk-v2', runtime_api_min=42, motion_validated=False,
                 files={name: dict(sha256=hashlib.sha256(data).hexdigest(), size=len(data)) for name, data in blobs.items()})
    blobs['bundle.json'] = json.dumps(index).encode()
    with tarfile.open(path, 'w:gz') as stream:
        for name, data in blobs.items():
            item = tarfile.TarInfo(name)
            item.size = len(data)
            stream.addfile(item, io.BytesIO(data))
        if extra:
            stream.addfile(extra, io.BytesIO(b'x' * extra.size))


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.bundle = self.base / 'policy.tar.gz'
        archive(self.bundle)
        self.source = self.base / 'policies'
        self.robotd = self.base / 'robotd'
        fixture(self.robotd)
        self.meta = json.loads((self.robotd / robot.MANIFEST).read_text())
        self.meta.update(api_version=42, execution_profiles=['hd1910-walk-v2'])
        (self.robotd / robot.MANIFEST).write_text(json.dumps(self.meta))
        self.lock = self.base / 'lock.yaml'
        self.lock.write_text('robotd: 1.2.3\nrobotd_manifest_sha256: ' + robot.digest(self.robotd / robot.MANIFEST) + '\npolicies: none\n')

    def assemble(self):
        policy.assemble(self.bundle, policy.digest(self.bundle), self.source, self.lock)

    def test_none_is_optional_but_unlocked_component_is_refused(self):
        self.assertIsNone(policy.verified(self.source, self.lock, self.robotd))
        self.source.mkdir()
        with self.assertRaisesRegex(ValueError, 'unlocked'):
            policy.verified(self.source, self.lock, self.robotd)

    def test_archive_pin_and_inventory_and_component_pin(self):
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            policy.assemble(self.bundle, '0' * 64, self.source, self.lock)
        self.assemble()
        self.assertEqual(policy.verified(self.source, self.lock, self.robotd)['profile'], 'hd1910-walk-v2')
        (self.source / policy.BUNDLE).write_bytes(b'tampered')
        with self.assertRaises((ValueError, tarfile.TarError)):
            policy.verified(self.source, self.lock, self.robotd)

    def test_does_not_replace_an_existing_component(self):
        self.assemble()
        with self.assertRaisesRegex(ValueError, 'exists'):
            self.assemble()

    def test_missing_runtime_capability_refused_even_with_high_api(self):
        self.assemble()
        self.meta.update(api_version=100, execution_profiles=['native'])
        (self.robotd / robot.MANIFEST).write_text(json.dumps(self.meta))
        self.lock.write_text(self.lock.read_text().replace(
            next(line.split(': ', 1)[1] for line in self.lock.read_text().splitlines() if line.startswith('robotd_manifest_sha256:')),
            robot.digest(self.robotd / robot.MANIFEST)))
        with self.assertRaisesRegex(ValueError, 'capability'):
            policy.verified(self.source, self.lock, self.robotd)

    def test_archive_traversal_links_duplicates_and_extra_members_refused(self):
        for name, kind in [('../escape', tarfile.REGTYPE), ('/escape', tarfile.REGTYPE),
                           ('models/walk/policy.onnx', tarfile.REGTYPE),
                           ('evil-link', tarfile.SYMTYPE), ('extra', tarfile.REGTYPE)]:
            with self.subTest(name=name):
                extra = tarfile.TarInfo(name)
                extra.type = kind
                extra.size = 1 if kind == tarfile.REGTYPE else 0
                archive(self.bundle, extra)
                with self.assertRaises(ValueError):
                    policy.inspect(self.bundle)
        self.assertFalse((self.base / 'escape').exists())

    def test_manifest_tamper_refused(self):
        self.assemble()
        (self.source / policy.MANIFEST).write_text('{}')
        with self.assertRaisesRegex(ValueError, 'not pinned'):
            policy.verified(self.source, self.lock, self.robotd)

    def test_too_many_zero_size_members_are_refused(self):
        with tarfile.open(self.bundle, 'w:gz') as stream:
            for n in range(257):
                stream.addfile(tarfile.TarInfo(f'empty-{n}'))
        with self.assertRaisesRegex(ValueError, 'too many'):
            policy.inspect(self.bundle)

    def test_candidate_install_never_selects_or_changes_live_config(self):
        self.assemble()
        root = self.base / 'root'
        config = root / 'etc/robot/robotd.toml'
        config.parent.mkdir(parents=True)
        config.write_text('existing IMU and joint calibration')
        current = root / 'opt/robot/policies/current'
        current.mkdir(parents=True)
        (current / 'existing').write_text('keep')
        policy.install(self.source, root, self.lock, self.robotd)
        policy.install(self.source, root, self.lock, self.robotd)
        self.assertEqual(config.read_text(), 'existing IMU and joint calibration')
        self.assertEqual(list(current.iterdir()), [current / 'existing'])
        files = list((root / 'opt/robot/policies/candidates').glob('*/models/walk/policy.onnx'))
        self.assertEqual(len(files), 1)
        files[0].write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'different contents'):
            policy.install(self.source, root, self.lock, self.robotd)

    def test_every_entrypoint_verifies_and_installs_candidates(self):
        assembly = (ROOT / "tools/assemble-components.sh").read_text("utf-8")
        self.assertIn('cp "$REPO_ROOT/components.lock.yaml" "$OUTPUT/components.lock.yaml"', assembly)
        self.assertNotIn('--lock "$REPO_ROOT/components.lock.yaml"', assembly)
        self.assertIn('--lock "$OUTPUT/components.lock.yaml"', assembly)
        for name in ['build-image.sh', 'build-from-armbian.sh', 'install.sh']:
            text = (ROOT / name).read_text('utf-8')
            self.assertIn('policy_component.py" verify', text)
            self.assertIn('policy_component.py" install', text)
        self.assertIn('policy_component.py" "$stage/$name/tools/', (ROOT / 'install.sh').read_text('utf-8'))


if __name__ == '__main__':
    unittest.main()
