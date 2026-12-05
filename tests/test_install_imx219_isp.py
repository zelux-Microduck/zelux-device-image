import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('isp_install', ROOT / 'tools/install-imx219-isp.py')
isp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(isp)


class IspInstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name)
        blob = bytearray(64)
        blob[:6] = b'\x7fELF\x02\x01'
        blob[18:20] = (183).to_bytes(2, 'little')
        for name in isp.NAMES:
            (self.source / name).write_bytes(blob)
        self.manifest = dict(schema='zelux.camera-isp-build/v1',
            source_commit='516fd7443810e0807b289829dbae1ae5a62e0cb5',
            archive_sha256='f02c6b51b3943566e4f7a1705c66fd8c08739c4588f7900ac933ec531aa50f0b',
            isp_version=602, profile='imx219_1080p_isp_cfg', lookup_frame_interval=1,
            libraries={name: isp.hashlib.sha256(blob).hexdigest() for name in isp.NAMES})
        self.save()

    def save(self):
        (self.source / 'manifest.json').write_text(json.dumps(self.manifest))

    def test_valid(self):
        self.assertEqual(isp.verify(self.source), self.manifest)

    def test_tampered_library(self):
        (self.source / isp.NAMES[0]).write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            isp.verify(self.source)

    def test_wrong_profile(self):
        self.manifest['lookup_frame_interval'] = 30
        self.save()
        with self.assertRaisesRegex(ValueError, 'provenance/profile'):
            isp.verify(self.source)

    def test_extra_file(self):
        (self.source / 'unexpected.so').touch()
        with self.assertRaisesRegex(ValueError, 'inventory'):
            isp.verify(self.source)

    def test_wrong_architecture_with_consistent_hash(self):
        path = self.source / isp.NAMES[0]
        blob = bytearray(path.read_bytes())
        blob[18:20] = (62).to_bytes(2, 'little')
        path.write_bytes(blob)
        self.manifest['libraries'][path.name] = isp.hashlib.sha256(blob).hexdigest()
        self.save()
        with self.assertRaisesRegex(ValueError, 'ARM ELF'):
            isp.verify(self.source)


if __name__ == '__main__':
    unittest.main()
