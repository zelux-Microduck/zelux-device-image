"""Exercise the overlay build/install/manifest pipeline without a host dtc."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GIT_BASH = Path(r"C:\Program Files\Git\bin\bash.exe")
BASH = shutil.which("bash") or (str(GIT_BASH) if GIT_BASH.is_file() else None)
REAL_DTC = shutil.which("dtc")
FDTOVERLAY = shutil.which("fdtoverlay")
FDTGET = shutil.which("fdtget")
OVERLAYS = ("rk3568-pwm12-m1", "rk3568-pwm13-m1", "sun60i-a733-pwm0-pe3", "sun60i-a733-pwm0-pb4")


@unittest.skipUnless(BASH, "bash is required to exercise the overlay build script")
class PwmOverlayBuildTests(unittest.TestCase):
    @unittest.skipUnless(REAL_DTC and FDTOVERLAY and FDTGET, "real device-tree tools are required")
    def test_orangepi_overlay_applies_to_vendor_shaped_fixture_without_moving_other_pins(self):
        base_source = '''/dts-v1/;
        / { compatible = "xunlong,orangepi-zero3w";
            pio: pinctrl {
                pwm0_0_pins_active: pwm0-active { pins = "PB4"; function = "pwm0_0"; };
                pwm0_0_pins_sleep: pwm0-sleep { pins = "PB4"; function = "gpio_in"; };
                other_pins: other-pins { pins = "PD1"; function = "pwm0_1"; };
            };
            pwm0: pwm { status = "okay"; #pwm-cells = <3>; };
            pwm0_0: channel0 { status = "disabled"; pinctrl-names = "active", "sleep";
                pinctrl-0 = <&pwm0_0_pins_active>; pinctrl-1 = <&pwm0_0_pins_sleep>; };
            pwm0_1: channel1 { status = "disabled"; pinctrl-0 = <&other_pins>; };
        };'''
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "base.dts"
            source.write_text(base_source)
            subprocess.run([REAL_DTC, "-@", "-q", "-I", "dts", "-O", "dtb", "-o", str(root / "base.dtb"), str(source)], check=True)
            def value(path, prop):
                return subprocess.check_output([FDTGET, "-t", "s", str(root / "result.dtb"), path, prop], text=True).strip()
            for pad in ("PB4", "PE3"):
                overlay = ROOT / f"device-tree/overlays/sun60i-a733-pwm0-{pad.lower()}.dts"
                subprocess.run([REAL_DTC, "-@", "-q", "-I", "dts", "-O", "dtb", "-o", str(root / "overlay.dtbo"), str(overlay)], check=True)
                subprocess.run([FDTOVERLAY, "-i", str(root / "base.dtb"), "-o", str(root / "result.dtb"), str(root / "overlay.dtbo")], check=True)
                self.assertEqual(value("/pinctrl/pwm0-active", "pins"), pad)
                self.assertEqual(value("/pinctrl/pwm0-sleep", "pins"), pad)
                self.assertEqual(value("/pinctrl/pwm0-active", "function"), "pwm0_0")
                self.assertEqual(value("/channel0", "status"), "okay")
                self.assertEqual(value("/channel1", "status"), "disabled")
                self.assertEqual(value("/pinctrl/other-pins", "pins"), "PD1")

    @unittest.skipUnless(REAL_DTC, "real dtc compiler is not installed")
    def test_trusted_overlay_sources_compile_with_real_dtc(self) -> None:
        with tempfile.TemporaryDirectory(prefix="zelux-pwm-dtc-") as tmp:
            for overlay in OVERLAYS:
                source = ROOT / "device-tree/overlays" / f"{overlay}.dts"
                output = Path(tmp) / f"{overlay}.dtbo"
                subprocess.run(
                    [REAL_DTC, "-@", "-q", "-I", "dts", "-O", "dtb", "-o",
                     str(output), str(source)],
                    check=True,
                    capture_output=True,
                )
                self.assertGreater(output.stat().st_size, 0)

    @unittest.skipUnless(BASH and REAL_DTC, "bash and real dtc are required")
    def test_build_script_with_real_dtc_emits_matching_manifest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="zelux-pwm-real-build-") as tmp:
            root = Path(tmp)
            boot_root, rootfs_root = root / "boot", root / "rootfs"
            subprocess.run(
                [BASH, str(ROOT / "tools/build-pwm-overlays.sh"), str(boot_root),
                 str(rootfs_root), str(ROOT / "device-tree/overlays")],
                check=True,
                capture_output=True,
            )
            manifest = rootfs_root / "usr/share/zelux/pwm-overlays.sha256"
            rows = [line.split() for line in manifest.read_text(encoding="ascii").splitlines()]
            self.assertEqual([row[1] for row in rows],
                             [name + ".dtbo" for name in OVERLAYS])
            for digest, filename in rows:
                artifact = boot_root / "overlay-user" / filename
                self.assertGreater(artifact.stat().st_size, 0)
                self.assertEqual(digest, hashlib.sha256(artifact.read_bytes()).hexdigest())

    def test_build_script_installs_all_artifacts_and_matching_manifest(self) -> None:
        with tempfile.TemporaryDirectory(prefix="zelux-pwm-build-") as tmp:
            root = Path(tmp)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            fake_dtc = fake_bin / "dtc"
            fake_dtc.write_text(
                "#!/bin/sh\n"
                "set -eu\n"
                "out=''\n"
                "input=''\n"
                "while [ $# -gt 0 ]; do\n"
                "  if [ \"$1\" = '-o' ]; then out=$2; shift 2; else input=$1; shift; fi\n"
                "done\n"
                "cp \"$input\" \"$out\"\n",
                encoding="utf-8",
                newline="\n",
            )
            fake_dtc.chmod(0o755)
            boot_root = root / "boot"
            rootfs_root = root / "rootfs"
            env = os.environ.copy()
            env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
            subprocess.run(
                [BASH, str(ROOT / "tools/build-pwm-overlays.sh"), str(boot_root),
                 str(rootfs_root), str(ROOT / "device-tree/overlays")],
                check=True,
                capture_output=True,
                env=env,
            )

            overlay_dir = boot_root / "overlay-user"
            manifest = rootfs_root / "usr/share/zelux/pwm-overlays.sha256"
            rows = [line.split() for line in manifest.read_text(encoding="ascii").splitlines()]
            self.assertEqual([row[1] for row in rows],
                             [name + ".dtbo" for name in OVERLAYS])
            for digest, filename in rows:
                artifact = overlay_dir / filename
                self.assertEqual(digest, hashlib.sha256(artifact.read_bytes()).hexdigest())
                self.assertTrue(artifact.stat().st_mode & 0o444)


if __name__ == "__main__":
    unittest.main()
