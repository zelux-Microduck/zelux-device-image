"""Board configuration is offline data, not authority to probe or move hardware."""
import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "board_profile", ROOT / "overlay/usr/local/lib/zelux/board_profile.py")
board = importlib.util.module_from_spec(spec)
spec.loader.exec_module(board)
PROFILES = ROOT / "profiles/boards"


class BoardProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.agent_template = ROOT / "overlay/etc/zelux/zelux.toml"
        self.robot_template = ROOT / "profiles/robotd/radxa-zero3w-feetech-qingmu-a1.toml"

    def resolve(self, name="generic-linux", **kwargs):
        return board.resolve(PROFILES, self.root, name, **kwargs)

    def apply(self, data):
        board.apply(data, self.root, self.agent_template, self.robot_template)

    def test_profiles_validate_and_orangepi_requires_explicit_selection(self):
        for path in PROFILES.glob("*.json"):
            board.validate(board.read_json(path))
        data = self.resolve("orangepi-zero3w")
        self.assertEqual(data["status"], "manual")
        self.assertEqual(data["settings"]["servo_port"], "/dev/ttyS0")
        self.assertEqual(data["pwm_setup"], board.ORANGE_PWM)
        self.assertEqual(board.runtime_env(data)["ZELUX_PIPER_CPUS"], "0,1")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_manual_requires_wiring_and_does_not_guess_radxa(self):
        with self.assertRaisesRegex(ValueError, "explicit --servo-port"):
            self.resolve()
        with self.assertRaisesRegex(ValueError, "not identified"):
            self.resolve("auto")
        data = self.resolve(servo_port="/dev/ttyUSB0")
        self.assertIsNone(data["settings"]["i2c_bus"])
        self.assertIsNone(data["pwm_setup"])
        self.assertFalse(data["legacy_wifi_recovery"])
        self.assertEqual(board.runtime_env(data)["ZELUX_I2C_BUS"], "-1")
        self.assertEqual(board.runtime_env(data)["ZELUX_PWM_SETUP_PROFILE"], "")
        self.assertNotIn("ZELUX_PIPER_CPUS", board.runtime_env(data))

    def test_radxa_detection_and_identity_rejection(self):
        tree = self.root / "proc/device-tree"
        tree.mkdir(parents=True)
        (tree / "model").write_bytes(b"Radxa ZERO 3\0")
        (tree / "compatible").write_bytes(b"radxa,zero3-aic8800ds2\0rockchip,rk3566\0")
        (self.root / "proc/cmdline").write_text("console=ttyFIQ0,1500000 console=tty1")
        data = self.resolve("auto", check_identity=True)
        self.assertEqual(data["id"], "radxa-zero3w")
        self.assertEqual(board.runtime_env(data)["ZELUX_PWM_SETUP_PROFILE"], "radxa-zero3-armbian-rk35xx-pwm.v1")
        self.assertEqual(data["settings"], {"servo_port": "/dev/ttyS2", "i2c_bus": 3})
        (tree / "model").write_bytes(b"Radxa ZERO 3E\0")
        with self.assertRaises(ValueError):
            self.resolve("auto", check_identity=True)
        (tree / "compatible").write_bytes(b"other,vendor\0")
        with self.assertRaises(ValueError):
            self.resolve("radxa-zero3w", check_identity=True)

    def test_initial_materialization_uses_same_runtime_and_no_wrong_pins(self):
        data = self.resolve(servo_port="/dev/ttyS1", i2c_bus=1)
        self.apply(data)
        agent = board.toml(self.root / "etc/zelux/zelux.toml")
        robot = board.toml(self.root / "etc/robot/robotd.toml")
        self.assertEqual(agent["servo"]["port"], "/dev/ttyS1")
        self.assertEqual(agent["i2c"]["bus"], 1)
        self.assertEqual(agent["fan"]["channel"], [])
        self.assertEqual(robot["bus"]["port"], "/dev/ttyS1")
        self.assertEqual(robot["bus"]["protocol"], "feetech-sts")
        self.assertEqual(robot["bus"]["imu"]["model"], "qingmu-a1")
        rules = (self.root / "etc/udev/rules.d/99-zelux.rules").read_text()
        self.assertIn('KERNEL=="ttyS1"', rules)
        self.assertIn('KERNEL=="i2c-1"', rules)
        self.assertNotIn("ttyS2", rules)
        self.assertNotIn("i2c-3", rules)
        self.assertFalse(board.wifi_recovery_allowed(self.root))
        self.assertEqual(board.selected(self.root)["id"], "generic-linux")

    def test_no_i2c_is_explicitly_disabled(self):
        self.apply(self.resolve(servo_port="/dev/ttyUSB0"))
        self.assertEqual(board.toml(self.root / "etc/zelux/zelux.toml")["i2c"]["bus"], -1)
        self.assertNotIn("i2c-dev", (self.root / "etc/udev/rules.d/99-zelux.rules").read_text())

    def test_upgrade_preserves_every_byte_of_calibration_policy_and_wiring(self):
        self.apply(self.resolve(servo_port="/dev/ttyS1", i2c_bus=1))
        path = self.root / "etc/robot/robotd.toml"
        text = path.read_text() + '\n[policy]\nprofile="hd1910-skills-v1"\n# local mapping\n[bus.extra]\ndirections=[-1,1]\n'
        path.write_text(text, encoding="utf-8")
        before = {p: p.read_bytes() for p in (path, self.root / "etc/zelux/zelux.toml")}
        self.apply(self.resolve("auto"))
        for p, content in before.items():
            self.assertEqual(p.read_bytes(), content)
        with self.assertRaisesRegex(ValueError, "migration"):
            self.resolve("radxa-zero3w")
        with self.assertRaisesRegex(ValueError, "overwrite existing serial"):
            self.resolve(servo_port="/dev/ttyS2")

    def test_disagreement_refuses_before_any_writes(self):
        self.apply(self.resolve(servo_port="/dev/ttyS1"))
        path = self.root / "etc/robot/robotd.toml"
        path.write_text('[bus]\nport="/dev/ttyS2"\n')
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.resolve("auto")
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_invalid_parameters_and_cross_board_pwm_are_rejected(self):
        for port in ("/dev/ttyS1\nRULE", "/dev/../etc/passwd", "/tmp/ttyS1", "/dev/ttyS1;id"):
            with self.subTest(port=port), self.assertRaises(ValueError):
                self.resolve(servo_port=port)
        for bus in (-1, 256, True):
            with self.subTest(bus=bus), self.assertRaises(ValueError):
                self.resolve(servo_port="/dev/ttyS1", i2c_bus=bus)
        data = self.resolve(servo_port="/dev/ttyS1")
        bad = copy.deepcopy(data)
        bad["pwm_setup"] = board.RADXA_PWM
        with self.assertRaisesRegex(ValueError, "another board"):
            board.validate(bad)

    def test_bad_selected_profile_fails_closed(self):
        path = self.root / board.SELECTION
        path.parent.mkdir(parents=True)
        path.write_text('{"schema":"wrong"}')
        with self.assertRaises(ValueError):
            board.selected(self.root)

    def test_existing_disabled_i2c_and_legacy_tof_override_are_preserved(self):
        self.apply(self.resolve(servo_port="/dev/ttyUSB0"))
        self.assertIsNone(self.resolve("auto")["settings"]["i2c_bus"])
        with self.assertRaisesRegex(ValueError, "overwrite existing I2C"):
            self.resolve("auto", i2c_bus=1)
        path = self.root / "etc/zelux/zelux.toml"
        path.write_text(path.read_text("utf-8").replace("[tof]", "[tof]\nbus = 2"), encoding="utf-8")
        data = self.resolve("auto")
        self.assertEqual(data["settings"]["i2c_bus"], 2)
        self.apply(data)
        self.assertIn("bus = 2", path.read_text("utf-8"))

    def test_scalar_rendering_preserves_other_tables(self):
        original = '[bus]\nprotocol="feetech-sts"\n[bus.imu]\nmodel="qingmu-a1"\n'
        result = board.replace_key(original, "bus", "port", '"/dev/ttyS1"')
        self.assertEqual(board.tomllib.loads(result)["bus"]["port"], "/dev/ttyS1")
        self.assertIn('[bus.imu]\nmodel="qingmu-a1"', result)

    def test_console_guard_and_orangepi_manual_preflight(self):
        tree = self.root / "proc/device-tree"
        tree.mkdir(parents=True)
        (tree / "compatible").write_bytes(b"xunlong,orangepi-zero3w\0arm,sun60iw2p1\0")
        cmdline = self.root / "proc/cmdline"
        for content in ("console=ttyS0,115200 console=tty1", "console=tty1 earlycon",
                        "earlyprintk=sunxi-uart,0x02500000"):
            cmdline.write_text(content)
            with self.assertRaisesRegex(ValueError, "system console"):
                self.resolve("orangepi-zero3w", check_identity=True)
        cmdline.write_text("console=tty1")
        data = self.resolve("orangepi-zero3w", check_identity=True)
        self.assertEqual(data["settings"]["servo_port"], "/dev/ttyS0")
        self.assertEqual(self.resolve("auto", check_identity=True)["id"], "orangepi-zero3w")
        active = self.root / "sys/class/tty/console/active"
        active.parent.mkdir(parents=True)
        active.write_text("tty1 ttyS0")
        with self.assertRaisesRegex(ValueError, "active console"):
            board.assert_serial_console_free("/dev/ttyS0", self.root)
        cmdline.unlink()
        with self.assertRaisesRegex(ValueError, "unavailable"):
            board.assert_serial_console_free("/dev/ttyS0", self.root)


if __name__ == "__main__":
    unittest.main()
