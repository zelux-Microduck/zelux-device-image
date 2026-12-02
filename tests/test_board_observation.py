"""Observation reads metadata only; it must never infer safe pin mappings."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("board_observation", ROOT / "tools/collect-board-info.py")
observation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(observation)


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def put(self, name, content=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def snapshot(self):
        return {str(p.relative_to(self.root)): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file()}

    def test_empty_or_unsupported_root_is_not_mistaken_for_a_supported_board(self):
        result = observation.collect(self.root)
        self.assertIsNone(result["model"])
        self.assertFalse(result["pin_compatibility_verified"])
        self.assertEqual(result["serial"], [])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_collects_metadata_without_modifying_or_opening_devices(self):
        self.put("proc/device-tree/model", "Example board\0")
        self.put("proc/device-tree/compatible", "example,board\0example,soc\0")
        self.put("proc/device-tree/aliases/serial2", "/soc/serial@1234\0")
        self.put("proc/device-tree/aliases/ethernet0", "not-collected")
        self.put("proc/cmdline", "console=ttyS0,115200 root=hidden token=secret")
        self.put("proc/sys/kernel/osrelease", "6.1-test")
        self.put("etc/os-release", 'ID=debian\nPRETTY_NAME="Debian"\nPRIVATE=secret')
        self.put("boot/orangepiEnv.txt", "overlays=uart2 pwm1\npassword=secret")
        self.put("sys/class/tty/ttyS2/device/of_node/compatible", "serial")
        self.put("dev/ttyS2", "DO NOT OPEN")
        self.put("sys/class/pwm/pwmchip4/npwm", "1")
        self.put("sys/class/pwm/pwmchip4/export", "DO NOT WRITE")
        self.put("sys/class/gpio/gpiochip0/label", "example-pinctrl")
        before = self.snapshot()
        result = observation.collect(self.root)
        self.assertEqual(result["compatible"], ["example,board", "example,soc"])
        self.assertEqual(result["serial"][0]["device"], "/dev/ttyS2")
        self.assertEqual(result["pwm"][0]["npwm"], "1")
        self.assertEqual(result["console_arguments"], ["console=ttyS0,115200"])
        self.assertNotIn("secret", json.dumps(result))
        self.assertEqual(before, self.snapshot())
        self.assertFalse(result["pin_compatibility_verified"])

    def test_firmware_tree_fallback_and_hat_contract(self):
        self.put("sys/firmware/devicetree/base/model", "Fallback board\0")
        self.assertEqual(observation.collect(self.root)["model"], "Fallback board")
        contract = json.loads((ROOT / "profiles/hats/rpi-robot-hat.json").read_text("utf-8"))
        self.assertEqual(contract["uart"]["tx_header_pin"], 8)
        self.assertEqual(contract["uart"]["rx_header_pin"], 10)
        self.assertEqual(contract["fan_existing_wiring"]["pwm_header_pin"], 21)
        self.assertEqual(contract["fan_existing_wiring"]["tach_header_pin"], 24)
        self.assertFalse(contract["authorizes_board_pinmux"])

    def test_resolves_pinctrl_without_inferring_header_pins(self):
        self.put("proc/device-tree/soc/uart@2500000/status", "okay\0")
        self.put("proc/device-tree/soc/uart@2500000/pinctrl-names", "default\0sleep\0")
        self.put("proc/device-tree/soc/uart@2500000/bluetooth/compatible", "example,bt\0")
        self.put("proc/device-tree/soc/pinctrl/uart-pins/pins", "TEST0\0TEST1\0")
        self.put("proc/device-tree/soc/pinctrl/uart-pins/function", "uart0\0")
        handle = self.root / "proc/device-tree/soc/pinctrl/uart-pins/phandle"
        handle.write_bytes((31).to_bytes(4, "big"))
        state = self.root / "proc/device-tree/soc/uart@2500000/pinctrl-0"
        state.write_bytes((31).to_bytes(4, "big") + (99).to_bytes(4, "big"))
        (state.parent / "pinctrl-1").write_bytes(b"bad")
        before = self.snapshot()
        result = observation.collect(self.root)
        controller = result["device_tree_pinmux"][0]
        self.assertTrue(controller["bluetooth_child_present"])
        self.assertEqual(controller["pinctrl"][0]["groups"][0]["pins"], ["TEST0", "TEST1"])
        self.assertIsNone(controller["pinctrl"][0]["groups"][1]["node"])
        self.assertFalse(controller["pinctrl"][1]["valid_cells"])
        self.assertFalse(result["pin_compatibility_verified"])
        self.assertEqual(before, self.snapshot())

    def test_vendor_pwm_channel_nodes_and_early_console_are_visible(self):
        self.put("proc/device-tree/soc/pwm0@2527010/status", "disabled\0")
        self.put("proc/device-tree/soc/s_pwm0@7023010/status", "disabled\0")
        self.put("proc/cmdline", "console=tty1 earlycon earlyprintk=sunxi-uart,0x02500000")
        result = observation.collect(self.root)
        self.assertEqual(len(result["device_tree_pinmux"]), 2)
        self.assertIn("earlycon", result["console_arguments"])
        self.assertIn("earlyprintk=sunxi-uart,0x02500000", result["console_arguments"])
