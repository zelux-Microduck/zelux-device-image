import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
import test_board_uart_preparation as fixtures

ROOT = Path(__file__).resolve().parents[1]
if os.name == "posix":
    loader = importlib.machinery.SourceFileLoader("orange_setup", str(ROOT / "overlay/usr/local/sbin/zelux-pwm-setupd"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    setup = importlib.util.module_from_spec(spec)
    loader.exec_module(setup)


@unittest.skipUnless(os.name == "posix", "Linux root helper")
class OrangePwmSetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        tree = self.root / "tree"
        tree.mkdir()
        self.tree = tree
        (tree / "compatible").write_bytes(b"xunlong,orangepi-zero3w\0arm,sun60iw2p1\0")
        (tree / "model").write_text("Orange Pi Zero 3W")
        boot = self.root / "boot"
        boot.mkdir()
        command = fixtures.COMMAND + b"# overlay_error user_overlays overlay-user\n"
        (boot / "boot.cmd").write_bytes(command)
        (boot / "boot.scr").write_bytes(fixtures.image(command))
        (boot / "armbianEnv.txt").write_text(fixtures.ENV)
        armbian = self.root / "armbian-release"
        armbian.write_text("ID=armbian")
        self.board = self.root / "board.json"
        self.board.write_text(json.dumps({"schema":"zelux.board-profile/v1", "id":"orangepi-zero3w", "pwm_setup":setup.ORANGE_PROFILE}))
        self.manager = setup.SetupManager(boot_env=boot / "armbianEnv.txt", tree_root=tree,
            symbols_root=tree / "__symbols__", model_file=tree / "model", board_file=self.board,
            armbian_release=armbian, kernel_release="6.6.98-vendor-sun60iw2", pwm_root=self.root / "pwm",
            state_dir=self.root / "state", gpio_root=self.root / "gpio")

    def test_profile_scoped_to_orange_board_and_boot_chain(self):
        self.assertEqual(self.manager._profile_error(), "")
        self.assertEqual(list(self.manager.pin_overlays), ["orangepi-zero3w-pin21-pwm0-pe3"])
        self.board.write_text('{"schema":"zelux.board-profile/v1","id":"radxa-zero3w","pwm_setup":"radxa-zero3-armbian-rk35xx-pwm.v1"}')
        self.assertNotEqual(self.manager._profile_error(), "")

    def test_corrupt_boot_script_is_not_accepted(self):
        (self.root / "boot/boot.scr").write_bytes(b"corrupt")
        self.assertTrue(self.manager._profile_error())

    def test_wrong_dtb_or_kernel_rejected(self):
        self.manager.kernel_release = "6.1.vendor-rk35xx"
        self.assertTrue(self.manager._profile_error())
        self.manager.kernel_release = "6.6.98-vendor-sun60iw2"
        with (self.root / "boot/armbianEnv.txt").open("a") as stream:
            stream.write("fdtfile=other.dtb\n")
        self.assertTrue(self.manager._profile_error())

    def test_preview_preserves_unrelated_env_and_rejects_radxa_pin(self):
        self.manager._tree_mapping = lambda _: {"compatible":True, "ready":False}
        self.manager._overlay_available = lambda _: True
        preview = self.manager.preview("orangepi-zero3w-pin21-pwm0-pe3")
        self.assertIn("sun60i-a733-pwm0-pe3", preview["diff"])
        result = self.manager.apply("orangepi-zero3w-pin21-pwm0-pe3", preview["token"], True)
        self.assertTrue(result["reboot_required"])
        self.assertIn("rootdev=UUID=test", (self.root / "boot/armbianEnv.txt").read_text())
        with self.assertRaises(setup.SetupError):
            self.manager.preview("radxa-zero3w-pin21-pwm12-m1")

    def test_runtime_mapping_requires_pe3_not_default_pb4_and_resolves_parent_chip(self):
        symbols = self.tree / "__symbols__"
        symbols.mkdir()
        for name, relative in (("pwm0", "soc/pwm"), ("pwm0_0", "soc/channel0"), ("pwm0_0_pins_active", "soc/pinctrl/active")):
            (symbols / name).write_bytes(("/" + relative + "\0").encode())
            (self.tree / relative).mkdir(parents=True, exist_ok=True)
        parent = self.tree / "soc/pwm"
        channel = self.tree / "soc/channel0"
        group = self.tree / "soc/pinctrl/active"
        (parent / "status").write_bytes(b"okay\0")
        (channel / "status").write_bytes(b"okay\0")
        (channel / "pinctrl-names").write_bytes(b"active\0sleep\0")
        (channel / "pinctrl-0").write_bytes(b"\0\0\0\x12")
        (group / "phandle").write_bytes(b"\0\0\0\x12")
        (group / "pins").write_bytes(b"PB4\0")
        (group / "function").write_bytes(b"pwm0_0\0")
        chip = self.root / "pwm/pwmchip9"
        (chip / "device").mkdir(parents=True)
        (chip / "device/of_node").symlink_to(parent, target_is_directory=True)
        (chip / "npwm").write_text("10")
        pin_id = "orangepi-zero3w-pin21-pwm0-pe3"
        self.assertFalse(self.manager._tree_mapping(pin_id)["ready"])
        (group / "pins").write_bytes(b"PE3\0")
        result = self.manager._tree_mapping(pin_id)
        self.assertTrue(result["ready"], result)
        self.assertEqual(result["controller"]["chip"], 9)
        self.assertEqual(self.manager._pe3_conflict(), "")
        (channel / "status").write_bytes(b"disabled\0")
        self.assertFalse(self.manager._tree_mapping(pin_id)["ready"])

    def test_enabled_spi_cannot_be_overwritten_by_pwm(self):
        group = self.tree / "soc/pinctrl/spi"
        group.mkdir(parents=True)
        (group / "pins").write_bytes(b"PE2\0PE3\0PE1\0")
        (group / "phandle").write_bytes(b"\0\0\0\x13")
        consumer = self.tree / "soc/spi3"
        consumer.mkdir()
        (consumer / "status").write_bytes(b"okay\0")
        (consumer / "pinctrl-0").write_bytes(b"\0\0\0\x13")
        self.assertIn("PE3", self.manager._profile_error())
        (consumer / "status").write_bytes(b"disabled\0")
        self.assertEqual(self.manager._profile_error(), "")


if __name__ == "__main__":
    unittest.main()
