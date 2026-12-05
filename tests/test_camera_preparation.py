import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('prepare_camera', ROOT / 'tools/prepare-camera.py')
camera = importlib.util.module_from_spec(spec)
spec.loader.exec_module(camera)


class CameraPreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name, blob in {
            'sys/firmware/devicetree/base/compatible': b'xunlong,orangepi-zero3w\0arm,sun60iw2p1\0',
            'proc/sys/kernel/osrelease': b'6.6.98-vendor-sun60iw2',
            'dev/video0': b'',
        }.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob)
        self.runner = Mock()
        self.lookup = patch.object(camera, 'executable', side_effect=lambda name: '/usr/sbin/' + name)
        self.lookup.start()
        self.addCleanup(self.lookup.stop)

    def prepare(self, apply=False, board='orangepi-zero3w'):
        camera.prepare(board, self.root, apply, self.runner)

    def test_preview_never_writes_or_loads(self):
        self.prepare()
        self.assertFalse((self.root / camera.TARGET).exists())
        self.assertEqual([c.args[0][0] for c in self.runner.call_args_list], ['/usr/sbin/modinfo'] * 2)

    def test_apply_order_and_idempotence(self):
        self.prepare(True)
        self.assertEqual((self.root / camera.TARGET).read_text(), camera.CONTENT)
        self.assertEqual([c.args[0] for c in self.runner.call_args_list][-2:],
                         [['/usr/sbin/modprobe', 'imx219'], ['/usr/sbin/modprobe', 'vin_v4l2']])
        self.prepare(True)
        self.assertEqual((self.root / camera.TARGET).read_text(), camera.CONTENT)

    def test_wrong_board_or_kernel_refused_before_probe(self):
        with self.assertRaises(ValueError):
            self.prepare(True, 'radxa-zero3w')
        (self.root / 'proc/sys/kernel/osrelease').write_text('6.12-generic')
        with self.assertRaises(ValueError):
            self.prepare(True)
        self.runner.assert_not_called()
        self.assertFalse((self.root / camera.TARGET).exists())

    def test_existing_custom_config_preserved(self):
        target = self.root / camera.TARGET
        target.parent.mkdir(parents=True)
        target.write_text('# custom\n')
        with self.assertRaises(ValueError):
            self.prepare(True)
        self.assertEqual(target.read_text(), '# custom\n')

    def test_missing_module_fails_before_config_write(self):
        self.runner.side_effect = subprocess.CalledProcessError(1, 'modinfo')
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare(True)
        self.assertFalse((self.root / camera.TARGET).exists())

    def test_missing_video_node_not_success(self):
        (self.root / 'dev/video0').unlink()
        with self.assertRaisesRegex(ValueError, 'video0 absent'):
            self.prepare(True)

    def test_failed_module_load_propagates(self):
        self.runner.side_effect = [None, None, subprocess.CalledProcessError(1, 'modprobe')]
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare(True)


if __name__ == '__main__':
    unittest.main()
