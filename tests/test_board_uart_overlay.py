"""Real dtc/fdtoverlay tests; no UART, system service or real boot files are touched."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import test_board_uart_preparation as fixture

uart = fixture.uart
BASE_DTS = '''/dts-v1/;
/ {
    compatible = "xunlong,orangepi-zero3w", "arm,sun60iw2p1";
    soc@3000000 {
        ccu: ccu@2002000 { compatible = "allwinner,sun60iw2-ccu"; #clock-cells = <1>; };
        pinctrl@2000000 {
            uart0_pins_active: uart0_pins@0 { pins = "", ""; function = "uart0"; };
            uart0_pins_sleep: uart0_pins@1 { pins = "", ""; function = "gpio_in"; };
            fan_pins { pins = "PE3"; function = "pwm0_0"; };
        };
        uart0: uart@2500000 { status = "okay"; clocks = <&ccu 154>; };
        uart1: uart@2501000 { status = "okay"; clocks = <&ccu 155>; bluetooth; };
    };
};
'''


class UartOverlaySourceTests(unittest.TestCase):
    def test_single_file_tool_embeds_exact_packaged_source(self):
        path = fixture.ROOT / "device-tree/overlays" / (uart.UART_OVERLAY + ".dts")
        self.assertEqual(path.read_text(), uart.UART_DTS)

    def test_missing_base_dtb_is_rejected_without_invoking_commands(self):
        with tempfile.TemporaryDirectory() as root:
            def no_commands(_):
                self.fail("missing DTB must not invoke compiler")
            with self.assertRaisesRegex(ValueError, "base DTB missing"):
                uart.compile_uart_overlay(root, no_commands)


@unittest.skipUnless(all(shutil.which(t) for t in ("dtc", "fdtoverlay", "fdtget")),
                     "real device-tree-compiler tools required")
class RealUartOverlayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = self.root / "boot/dtb/allwinner/sun60i-a733-orangepi-zero3w.dtb"
        self.base.parent.mkdir(parents=True)

    def base_dtb(self, source=BASE_DTS):
        path = self.root / "base.dts"
        path.write_text(source)
        subprocess.run(["dtc", "-@", "-q", "-I", "dts", "-O", "dtb", "-o", str(self.base), str(path)],
                       check=True, capture_output=True)

    def test_compile_apply_and_clock_fix_preserve_bluetooth_and_fan(self):
        self.base_dtb()
        before = self.base.read_bytes()
        artifact = uart.compile_uart_overlay(self.root)
        self.assertEqual(artifact[:4], bytes.fromhex("d00dfeed"))
        self.assertEqual(self.base.read_bytes(), before)
        overlay, merged = self.root / "uart.dtbo", self.root / "merged.dtb"
        overlay.write_bytes(artifact)
        subprocess.run(["fdtoverlay", "-i", str(self.base), "-o", str(merged), str(overlay)], check=True)
        for node, prop, expected in (
            ("/soc@3000000/uart@2501000", "status", "okay"),
            ("/soc@3000000/pinctrl@2000000/fan_pins", "pins", "PE3"),
            ("/soc@3000000/pinctrl@2000000/fan_pins", "function", "pwm0_0"),
        ):
            result = subprocess.run(["fdtget", "-t", "s", str(merged), node, prop],
                                    check=True, capture_output=True, text=True)
            self.assertEqual(result.stdout.strip(), expected)

    def test_unknown_ccu_binding_is_rejected(self):
        self.base_dtb(BASE_DTS.replace("allwinner,sun60iw2-ccu", "other,ccu"))
        with self.assertRaisesRegex(ValueError, "unverified UART clock provider"):
            uart.compile_uart_overlay(self.root)

    def test_existing_ccu_assignments_are_not_overwritten(self):
        self.base_dtb(BASE_DTS.replace('#clock-cells = <1>;', '#clock-cells = <1>; assigned-clock-rates = <100000000>;'))
        with self.assertRaisesRegex(ValueError, "already has assigned clocks"):
            uart.compile_uart_overlay(self.root)

    def test_missing_symbols_and_invalid_base_fail_closed(self):
        self.base_dtb(BASE_DTS.replace("uart0_pins_active:", "unrelated:"))
        with self.assertRaises(ValueError):
            uart.compile_uart_overlay(self.root)
        self.base.write_bytes(b"not a DTB")
        with self.assertRaises(ValueError):
            uart.compile_uart_overlay(self.root)
