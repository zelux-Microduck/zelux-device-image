import importlib.util
import json
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("migration", ROOT / "tools/migrate-board-config.py")
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


class BoardMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / "source"
        self.target = Path(self.temp.name) / "target"
        for root in (self.source, self.target):
            (root / "etc/robot").mkdir(parents=True)
            (root / "etc/zelux").mkdir()
            (root / "etc/zelux/zelux.toml").write_text('[system]\npassword="local-secret"\n[servo]\nport="/dev/ttyS2"\n[i2c]\nbus=3\n[fan]\nchannel=[]\n')
        (self.source / "etc/robot/robotd.toml").write_text('[bus]\nport="/dev/ttyS2"\n[bus.feetech]\nleg_ids_mirrored=true\n[bus.imu]\nmount_correction_wxyz=[0,0,0,1]\n[policy]\nenabled=true\nmodel="/opt/model.onnx"\n')
        (self.source / "var/lib/zelux").mkdir(parents=True)
        (self.source / "var/lib/zelux/servo_calib.json").write_text('{"10":{"direction":-1}}')
        self.identity("orangepi-zero3w")

    def identity(self, board_id):
        tree = self.target / "proc/device-tree"
        tree.mkdir(parents=True, exist_ok=True)
        compatible = {"radxa-zero3w": "radxa,zero-3w", "orangepi-zero3w": "xunlong,orangepi-zero3w"}[board_id]
        (tree / "compatible").write_bytes(compatible.encode() + b"\0")

    def plan(self, name="orangepi-zero3w", **kwargs):
        return migration.plan(self.source, self.target, name, ROOT / "profiles/boards", **kwargs)

    def test_preview_no_writes_preserves_robot_not_board_wiring(self):
        report, writes = self.plan()
        self.assertFalse((self.target / "etc/robot/robotd.toml").exists())
        robot = tomllib.loads(writes["etc/robot/robotd.toml"][1].decode())
        agent = tomllib.loads(writes["etc/zelux/zelux.toml"][1].decode())
        self.assertEqual(robot["bus"]["port"], "/dev/ttyS0")
        self.assertTrue(robot["bus"]["feetech"]["leg_ids_mirrored"])
        self.assertEqual(robot["bus"]["imu"]["mount_correction_wxyz"], [0,0,0,1])
        self.assertFalse(robot["policy"]["enabled"])
        self.assertEqual(agent["i2c"]["bus"], -1)
        self.assertEqual(agent["system"]["password"], "local-secret")
        self.assertNotIn("local-secret", json.dumps(report))

    def test_apply_confirmation_and_exact_backup(self):
        report, writes = self.plan()
        with self.assertRaisesRegex(ValueError, "same-robot"):
            migration.apply(report, writes)
        backup = Path(migration.apply(report, writes, same_robot=True, power_disconnected=True))
        self.assertEqual((backup / "etc/zelux/zelux.toml").read_bytes(), writes["etc/zelux/zelux.toml"][0])
        self.assertTrue((backup / "receipt.json").exists())
        self.assertEqual(json.loads((self.target / "var/lib/zelux/servo_calib.json").read_text()), {"10":{"direction":-1}})

    def test_intervening_edit_is_not_overwritten(self):
        report, writes = self.plan()
        (self.target / "etc/zelux/zelux.toml").write_text("# changed")
        with self.assertRaisesRegex(ValueError, "changed since"):
            migration.apply(report, writes, same_robot=True, power_disconnected=True)
        self.assertFalse((self.target / "var/lib/zelux/backup").exists())

    def test_target_old_fan_pins_are_not_migrated_silently(self):
        path = self.target / "var/lib/zelux-fan/inventory.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"instances":[{"pwm":{"chip":0},"tach_gpio":150}]}')
        with self.assertRaisesRegex(ValueError, "fan inventory"):
            self.plan()

    def test_old_local_i2c_imu_wiring_is_not_copied_to_another_board(self):
        path = self.source / "etc/robot/robotd.toml"
        path.write_text(path.read_text().replace("[bus.imu]", '[bus.imu]\nsource="i2c"'))
        with self.assertRaisesRegex(ValueError, "non-serial IMU"):
            self.plan()

    def test_cross_board_profiles_keep_manual_and_defaults_distinct(self):
        for name, port, bus in (("radxa-zero3w", "/dev/ttyS2", 3), ("orangepi-zero3w", "/dev/ttyS0", -1)):
            self.identity(name)
            report, writes = self.plan(name, servo_port=port)
            data = tomllib.loads(writes["etc/zelux/zelux.toml"][1].decode()) if "etc/zelux/zelux.toml" in writes else tomllib.loads((self.target / "etc/zelux/zelux.toml").read_text())
            self.assertEqual(data["i2c"]["bus"], bus)
            if name == "orangepi-zero3w":
                self.assertEqual(json.loads(writes["etc/zelux/board.json"][1])["status"], "manual")

    def test_partial_write_failure_restores_already_written_config(self):
        report, writes = self.plan()
        original_write = migration.write_atomic
        count = 0
        def fail_second(path, data, mode=0o644):
            nonlocal count
            count += 1
            if count == 2:
                raise OSError("simulated disk failure")
            return original_write(path, data, mode)
        with patch.object(migration, "write_atomic", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "disk failure"):
                migration.apply(report, writes, same_robot=True, power_disconnected=True)
        self.assertFalse((self.target / "etc/robot/robotd.toml").exists())
        self.assertEqual((self.target / "etc/zelux/zelux.toml").read_bytes(), writes["etc/zelux/zelux.toml"][0])

    def test_target_board_is_detected_and_cannot_be_overridden(self):
        report, _ = self.plan("auto")
        self.assertEqual(report["board"], "orangepi-zero3w")
        with self.assertRaisesRegex(ValueError, "automatic detection"):
            self.plan("radxa-zero3w")
        report, writes = self.plan()
        self.identity("radxa-zero3w")
        with self.assertRaisesRegex(ValueError, "changed since"):
            migration.apply(report, writes, same_robot=True, power_disconnected=True)

    def test_hat_migration_copies_only_logical_draft_and_fan_parameters(self):
        logical = {"schema": "zelux.hardware-topology/v1", "hats": [{"id": "hat-1", "profile_id": "elec-rpi-robot-hat-d1",
            "upstream": {"board_header": "main-40pin", "wiring": "standard"}}], "bindings": [{"device_id": "fan-1",
            "hat_id": "hat-1", "connector": "J7", "usage": "fan-pwm-with-optional-tach", "tach": True}]}
        (self.source / "var/lib/zelux/hardware-topology.json").write_text(json.dumps({**logical,
            "board_id": "radxa-zero3w", "board_fingerprint": "old-board"}))
        inventory = self.source / "var/lib/zelux-fan/inventory.json"
        inventory.parent.mkdir()
        inventory.write_text(json.dumps({"instances": [{"id": "fan-1", "name": "My fan", "pwm": {"chip": 4, "channel": 0},
            "pwm_pin": "radxa-zero3w-pin21-pwm12-m1", "tach_gpio": 150, "active_low": True,
            "period_ns": 40000, "pulses_per_rev": 2, "enabled": True}]}))
        _, writes = self.plan()
        draft = json.loads(writes["var/lib/zelux/hardware-draft.json"][1])
        self.assertEqual(draft["topology"], logical)
        self.assertTrue(draft["fan"]["active_low"])
        self.assertFalse(draft["electrical_confirmed"])
        self.assertNotIn("chip", json.dumps(draft))
        self.assertNotIn("150", json.dumps(draft))
        self.assertNotIn("var/lib/zelux/hardware-topology.json", writes)

    def test_existing_private_permissions_are_preserved(self):
        import os
        if os.name != "posix":
            self.skipTest("POSIX file modes")
        path = self.target / "etc/zelux/zelux.toml"
        path.chmod(0o600)
        report, writes = self.plan()
        migration.apply(report, writes, same_robot=True, power_disconnected=True)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
