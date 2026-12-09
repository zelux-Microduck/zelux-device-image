import importlib.util
from pathlib import Path
import runpy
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
            'sys/class/video4linux/video0/name': b'vin_video0\n',
            'dev/video0': b'',
        }.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob)
        self.runner = Mock()
        self.lookup = patch.object(camera, 'executable', side_effect=lambda name: '/usr/sbin/' + name)
        self.lookup.start()
        self.addCleanup(self.lookup.stop)
        self.enterContext(patch.object(camera, 'NODE_WAIT_SECONDS', 0))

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
        with self.assertRaisesRegex(ValueError, 'CAM1 VIN capture node absent'):
            self.prepare(True)
        self.assertFalse((self.root / camera.TARGET).exists())

    def test_uvc_or_another_vin_controller_cannot_stand_in_for_cam1(self):
        for name in ('USB Camera', 'vin_video1'):
            with self.subTest(name=name):
                (self.root / 'sys/class/video4linux/video0/name').write_text(name)
                with self.assertRaisesRegex(ValueError, 'CAM1 VIN capture node absent'):
                    self.prepare(True)
                self.assertFalse((self.root / camera.TARGET).exists())

    def test_cam1_can_be_enumerated_after_a_usb_camera(self):
        first = self.root / 'sys/class/video4linux/video0/name'
        second = self.root / 'sys/class/video4linux/video8/name'
        second.parent.mkdir(parents=True)
        first.rename(second)
        first.write_text('USB Camera')
        (self.root / 'dev/video8').touch()
        self.prepare(True)
        self.assertEqual(camera.cam1_node(self.root), self.root / 'dev/video8')

    def test_documented_manual_configuration_is_preserved_byte_for_byte(self):
        target = self.root / camera.TARGET
        target.parent.mkdir(parents=True)
        original = (ROOT / 'config/camera/imx219-sunxi.modules').read_bytes()
        target.write_bytes(original)
        self.prepare()
        self.prepare(True)
        self.assertEqual(target.read_bytes(), original)

    def test_failed_module_load_propagates(self):
        self.runner.side_effect = [None, None, subprocess.CalledProcessError(1, 'modprobe')]
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare(True)
        self.assertFalse((self.root / camera.TARGET).exists())


class CameraDiagnosticsTests(unittest.TestCase):
    def test_lists_vendor_and_standard_sensor_bindings_once(self):
        sensors = runpy.run_path(str(ROOT / 'tools/camera-diagnostics.py'))['imx219_nodes']
        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory)
            for prop, value in {
                'i2c/camera@10/compatible': b'sony,imx219\0',
                'vin/sensor@0/sensor0_mname': b'imx219\0',
                'vin/sensor@0/compatible': b'allwinner,sensor\0',
                'vin/sensor@1/compatible': b'sony,imx219\0',
                'vin/sensor@1/sensor1_mname': b'imx219_2\0',
                'vin/sensor@1/status': b'disabled\0',
                'vin/sensor_list@2/sensor00_mname': b'imx219\0',
            }.items():
                path = tree / prop
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(value)
            self.assertEqual(sensors(tree), [
                {'node': 'i2c/camera@10', 'compatible': 'sony,imx219', 'status': 'okay (implicit)'},
                {'node': 'vin/sensor@0', 'compatible': 'allwinner,sensor', 'status': 'okay (implicit)', 'module': 'imx219'},
                {'node': 'vin/sensor@1', 'compatible': 'sony,imx219', 'status': 'disabled', 'module': 'imx219_2'},
            ])


if __name__ == '__main__':
    unittest.main()
