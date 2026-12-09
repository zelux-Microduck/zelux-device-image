"""Launcher selection is read-only and must not fall back to guessed wiring."""
import importlib.machinery
import importlib.util
import os
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader(
    "board_launcher", str(ROOT / "overlay/usr/local/bin/zeluxd-run"))
spec = importlib.util.spec_from_loader(loader.name, loader)
launcher = importlib.util.module_from_spec(spec)
loader.exec_module(launcher)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.profile = types.ModuleType("board_profile")
        self.profile.selected = lambda: {"settings": {"servo_port": "/dev/ttyUSB0"}}
        self.profile.assert_serial_console_free = lambda port: None
        self.profile.runtime_env = lambda data: {
            "ZELUX_MODE": "linux", "ZELUX_BOARD_ID": "generic-linux",
            "ZELUX_BOARD_NAME": "Manual ARM64", "ZELUX_SERVO_PORT": "/dev/ttyUSB0",
            "ZELUX_I2C_BUS": "-1"}
        self.module_patch = patch.dict("sys.modules", {"board_profile": self.profile})
        self.module_patch.start()
        self.addCleanup(self.module_patch.stop)

    def test_selected_board_supplies_hardware_environment(self):
        with patch.dict(os.environ, {}, clear=True):
            env = launcher.build_env({})
        self.assertEqual(env["ZELUX_MODE"], "linux")
        self.assertEqual(env["ZELUX_SERVO_PORT"], "/dev/ttyUSB0")
        self.assertEqual(env["ZELUX_I2C_BUS"], "-1")

    def test_existing_selected_uart_cannot_be_silently_overridden(self):
        with self.assertRaisesRegex(ValueError, "serial port disagree"):
            launcher.build_env({"servo": {"port": "/dev/ttyS2"}})

    def test_camera_device_is_optional_and_keeps_usb_alias(self):
        alias = "/dev/v4l/by-id/usb-camera-video-index0"
        with patch.dict(os.environ, {}, clear=True):
            self.assertNotIn("ZELUX_CAMERA_DEVICE", launcher.build_env({}))
            self.assertEqual(launcher.build_env({"camera": {"device": alias}})["ZELUX_CAMERA_DEVICE"], alias)
        with self.assertRaisesRegex(ValueError, "camera.device"):
            launcher.build_env({"camera": {"device": 0}})

    def test_legacy_without_marker_preserves_radxa(self):
        self.profile.selected = lambda: None
        with patch.dict(os.environ, {}, clear=True):
            env = launcher.build_env({})
        self.assertEqual(env["ZELUX_MODE"], "radxa")
        self.assertEqual(env["ZELUX_SERVO_PORT"], "/dev/ttyS2")

    def test_local_i2c_override_must_agree_with_selection(self):
        with self.assertRaisesRegex(ValueError, "I2C bus disagree"):
            launcher.build_env({"tof": {"bus": 3}})

    def test_malformed_selection_refuses_start(self):
        def bad_selection():
            raise ValueError("invalid board profile")
        self.profile.selected = bad_selection
        with patch.object(launcher, "load_toml", return_value={}):
            self.assertEqual(launcher.main(["--check"]), launcher.EX_CONFIG)

    def test_selected_console_uart_refuses_start(self):
        def conflict(port):
            raise ValueError("servo UART is a system console")
        self.profile.assert_serial_console_free = conflict
        with self.assertRaisesRegex(ValueError, "system console"):
            launcher.build_env({})


if __name__ == "__main__":
    unittest.main()
