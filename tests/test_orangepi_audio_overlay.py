"""Compile and merge the D1 audio overlay without touching a boot partition."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "device-tree/overlays/sun60i-a733-d1-aic3104.dts"
BASE = """/dts-v1/;
/ {
    compatible = "xunlong,orangepi-zero3w";
    uart0 { clock-frequency = <48000000>; status = "okay"; };
    fan-pwm { status = "okay"; };
    hdmi { status = "okay"; };
    twi1 { status = "disabled"; };
    twi0: twi0 { #address-cells = <1>; #size-cells = <0>; status = "disabled"; };
    pio: pio {
        i2s0_pins_a: mclk { pins = "PB4"; function = "i2s0_mclk"; };
        i2s0_pins_b: bclk { pins = "PB5"; function = "i2s0_bclk"; };
        i2s0_pins_c: lrck { pins = "PB6"; function = "i2s0_lrck"; };
        i2s0_pins_d: din  { pins = "PB8"; function = "i2s0_din0"; };
        i2s0_pins_e: dout { pins = "PB7"; function = "i2s0_dout0"; };
    };
    i2s0_plat: i2s0 {
        status = "disabled"; #sound-dai-cells = <0>;
        pinctrl-names = "default", "sleep";
        pinctrl-0 = <&i2s0_pins_a>; pinctrl-1 = <&i2s0_pins_a>;
    };
    i2s0_mach: ac101 { status = "okay"; };
};
"""


@unittest.skipUnless(all(shutil.which(tool) for tool in ("dtc", "fdtoverlay", "fdtget")),
                     "device-tree-compiler tools required")
class D1AudioOverlayTests(unittest.TestCase):
    def test_resolved_routes_and_pin_ownership(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dts, dtb = root / "base.dts", root / "base.dtb"
            overlay, merged = root / "audio.dtbo", root / "merged.dtb"
            dts.write_text(BASE)
            for src, dst in ((dts, dtb), (SOURCE, overlay)):
                subprocess.run(["dtc", "-@", "-I", "dts", "-O", "dtb", "-o", dst, src], check=True)
            subprocess.run(["fdtoverlay", "-i", dtb, "-o", merged, overlay], check=True)

            def prop(path, name, fmt="s"):
                return subprocess.check_output(["fdtget", "-t", fmt, merged, path, name], text=True).strip()

            codec = "/twi0/codec@18"
            self.assertEqual(prop(codec, "reg", "x"), "18")
            self.assertEqual(prop(codec, "compatible"), "ti,tlv320aic3104")
            self.assertEqual(prop("/sound-aic3104", "soundcard-mach,name"), "aic3104")
            for child, device in (("codec", codec), ("cpu", "/i2s0")):
                self.assertEqual(prop("/sound-aic3104/soundcard-mach," + child, "sound-dai", "x"),
                                 prop(device, "phandle", "x"))
            groups = ["/pio/" + pin for pin in ("bclk", "lrck", "din", "dout")]
            expected = [prop(group, "phandle", "x") for group in groups]
            self.assertEqual(prop("/i2s0", "pinctrl-names").split(), ["default", "sleep"])
            for state in ("pinctrl-0", "pinctrl-1"):
                self.assertEqual(prop("/i2s0", state, "x").split(), expected)
            self.assertEqual([prop(group, "pins") for group in groups], ["PB5", "PB6", "PB8", "PB7"])
            self.assertEqual([prop(group, "function") for group in groups],
                             ["i2s0_bclk", "i2s0_lrck", "i2s0_din0", "i2s0_dout0"])
            for path in ("/twi0", "/i2s0", "/uart0", "/fan-pwm", "/hdmi"):
                self.assertEqual(prop(path, "status"), "okay")
            for path in ("/ac101", "/twi1"):
                self.assertEqual(prop(path, "status"), "disabled")
            self.assertEqual(prop("/uart0", "clock-frequency", "u"), "48000000")
