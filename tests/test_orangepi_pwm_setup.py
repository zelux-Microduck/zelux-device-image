import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
import test_board_uart_preparation as fixtures

ROOT = Path(__file__).resolve().parents[1]
PE3 = "orangepi-zero3w-pin21-pwm0-pe3"
PB4 = "orangepi-zero3w-pin7-pwm0-pb4"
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
        self.assertEqual(set(self.manager.pin_overlays), {PE3, PB4})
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

    def test_switch_replaces_existing_route_and_rollback_restores_it(self):
        env = self.manager.boot_env
        pe3 = self.manager.pin_overlays[PE3][4]
        pb4 = self.manager.pin_overlays[PB4][4]
        self.manager._tree_mapping = lambda pin: {"compatible": True, "ready": pin == PE3}
        self.manager._overlay_available = lambda _: True
        env.write_text(fixtures.ENV.replace("user_overlays=existing", f"user_overlays=existing {pe3} # fan"))
        preview = self.manager.preview(PB4)
        self.assertIn(f"+user_overlays=existing {pb4} # fan", preview["diff"])
        self.manager.apply(PB4, preview["token"], True)
        self.assertNotIn(pe3, env.read_text())
        self.assertTrue(self.manager.status()["reboot_required"])
        with env.open("a") as stream:
            stream.write("verbosity=2\n")
        self.manager.rollback(PB4, True)
        self.assertIn(f"user_overlays=existing {pe3} # fan", env.read_text())
        self.assertNotIn(pb4, env.read_text())
        self.assertIn("verbosity=2", env.read_text())

    def test_stock_pwm0_and_managed_route_normalized_in_single_write(self):
        env = self.manager.boot_env
        env.write_text(fixtures.ENV + "overlays=pwm0 pwm1 # stock\n")
        self.manager._tree_mapping = lambda pin: {"compatible": True, "ready": pin == PB4}
        self.manager._overlay_available = lambda _: True
        preview = self.manager.preview(PE3)
        self.assertIn("+overlays=pwm1 # stock", preview["diff"])
        self.manager.apply(PE3, preview["token"], True)
        self.manager.rollback(PE3, True)
        self.assertIn("overlays=pwm1 pwm0 # stock", env.read_text())

    def test_exported_and_kernel_owned_peer_cannot_be_moved(self):
        self.manager._overlay_available = lambda _: True
        exported = False
        self.manager._tree_mapping = lambda pin: {
            "compatible": True, "ready": pin == PE3, "pinctrl_active": pin == PE3,
            "controller": {"exported": exported}}
        preview = self.manager.preview(PB4)
        exported = True
        with self.assertRaisesRegex(setup.SetupError, "已导出"):
            self.manager.apply(PB4, preview["token"], True)
        with self.assertRaisesRegex(setup.SetupError, "已导出"):
            self.manager.preview(PB4)
        exported = False
        symbols = self.tree / "__symbols__"
        symbols.mkdir()
        (symbols / "pwm0").write_bytes(b"/pwm\0")
        for name, ref in (("pwm", 37), ("other", 93)):
            provider = self.tree / name
            provider.mkdir()
            (provider / "phandle").write_bytes(ref.to_bytes(4, "big"))
            (provider / "#pwm-cells").write_bytes((3).to_bytes(4, "big"))
        consumer = self.tree / "backlight"
        consumer.mkdir()
        specifiers = (93, 0, 20000, 0, 37, 0, 40000, 0)
        (consumer / "pwms").write_bytes(b"".join(n.to_bytes(4, "big") for n in specifiers))
        with self.assertRaisesRegex(setup.SetupError, "backlight"):
            self.manager.preview(PB4)
        (consumer / "status").write_bytes(b"disabled\0")
        self.assertEqual(self.manager.preview(PB4)["state"], "preview")

    def test_ambiguous_stock_and_custom_boot_options_can_be_resolved(self):
        env = self.manager.boot_env
        pe3 = self.manager.pin_overlays[PE3][4]
        env.write_text(fixtures.ENV.replace("existing", f"existing {pe3}") + "overlays=pwm0 uart6\n")
        self.manager._overlay_available = lambda _: True
        self.manager._tree_mapping = lambda pin: {"compatible": True, "ready": pin == PE3}
        self.assertEqual(self.manager.status()["state"], "overlay_required")
        self.manager.apply(PB4, self.manager.preview(PB4)["token"], True)
        self.assertNotIn(pe3, env.read_text())
        self.assertIn("overlays=uart6\n", env.read_text())
        self.assertTrue(self.manager.status()["reboot_required"])

    def test_runtime_mapping_requires_selected_pad_and_resolves_parent_chip(self):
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
        self.assertTrue(self.manager._tree_mapping(PB4)["ready"])
        (group / "pins").write_bytes(b"PE3\0")
        self.assertFalse(self.manager._tree_mapping(PB4)["ready"])
        result = self.manager._tree_mapping(pin_id)
        self.assertTrue(result["ready"], result)
        self.assertEqual(result["controller"]["chip"], 9)
        self.assertEqual(self.manager._pin_conflict(PE3), "")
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
        self.assertIn("PE3", self.manager._pin_conflict(PE3))
        self.assertEqual(self.manager._pin_conflict(PB4), "")
        (consumer / "status").write_bytes(b"disabled\0")
        self.assertEqual(self.manager._pin_conflict(PE3), "")
        (group / "pins").write_bytes(b"PB4\0")
        self.manager._tree_mapping = lambda pin: {"compatible": True, "ready": False}
        self.manager._overlay_available = lambda _: True
        preview = self.manager.preview(PB4)
        (consumer / "status").write_bytes(b"okay\0")
        with self.assertRaisesRegex(setup.SetupError, "PB4"):
            self.manager.apply(PB4, preview["token"], True)


if __name__ == "__main__":
    unittest.main()
