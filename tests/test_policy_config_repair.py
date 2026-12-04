import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('repair_policy', Path(__file__).resolve().parents[1] / 'tools/repair-policy-config.py')
repair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repair)


class RepairTests(unittest.TestCase):
    def test_preserves_unrelated_values_and_comments(self):
        text = '# keep\n[bus.imu]\nsource="imu-dxl"\nmodel="qingmu-a1"\n[policy]\n# keep\nground_pick_end_phase = 0.7 # retired\ngain=200\n[other]\nground_pick_end_phase=0.8\n'
        expected = text.replace('ground_pick_end_phase = 0.7 # retired\n', '')
        self.assertEqual(repair.repaired(text), expected)
        self.assertEqual(repair.repaired(expected), expected)

    def test_refuses_custom_value_and_invalid_toml(self):
        for text in ('[policy]\nground_pick_end_phase=0.8\n', '[policy\n'):
            with self.assertRaises(ValueError):
                repair.repaired(text)

    def test_preview_backup_and_idempotence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'robotd.toml'
            original = b'[policy]\nground_pick_end_phase=0.7\ngain=200\n'
            path.write_bytes(original)
            repair.repair(path)
            self.assertEqual(path.read_bytes(), original)
            repair.repair(path, True)
            backups = list(path.parent.glob('*.before-policy-repair-*'))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), original)
            self.assertEqual(path.read_bytes(), b'[policy]\ngain=200\n')
            repair.repair(path, True)
            self.assertEqual(len(list(path.parent.glob('*.before-policy-repair-*'))), 1)
