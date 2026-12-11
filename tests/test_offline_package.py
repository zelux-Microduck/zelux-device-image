"""Check the board setup tools and pinned codec sources shipped in offline packages."""
from __future__ import annotations

import hashlib
import os
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
GIT_BASH = Path(r"C:\Program Files\Git\bin\bash.exe")
BASH = shutil.which("bash") or (str(GIT_BASH) if GIT_BASH.is_file() else None)


class BundledCodecTests(unittest.TestCase):
    def test_board_preparation_verifies_the_checkout_before_building(self):
        tools = ROOT / "tools"
        prepare = runpy.run_path(str(tools / "prepare-orangepi-audio.py"))["main"]
        with patch("platform.release", return_value="6.6.98-vendor-sun60iw2"), \
                patch("platform.machine", return_value="aarch64"), patch.object(sys, "argv", ["prepare"]), \
                patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "verify")) as invoke:
            with self.assertRaises(subprocess.CalledProcessError):
                prepare()
            invoke.assert_called_once_with([sys.executable, tools / "fetch-orangepi-aic3x.py",
                                            "--verify", ROOT / "vendor-source"], check=True)

    def test_incomplete_or_modified_sources_fail_without_downloading_or_publishing(self):
        with tempfile.TemporaryDirectory() as tmp, patch("urllib.request.urlopen", side_effect=AssertionError):
            codec_source = runpy.run_path(str(ROOT / "tools/fetch-orangepi-aic3x.py"))
            fetch = codec_source["fetch"]
            source, target = Path(tmp) / "source", Path(tmp) / "target"
            with self.assertRaises(FileNotFoundError):
                codec_source["verify_tree"](source)
            self.assertFalse(source.exists())
            shutil.copytree(ROOT / "vendor-source", source)
            codec = source / "sound/soc/codecs/tlv320aic3x-i2c.c"
            codec.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                fetch(target, source)
            self.assertFalse(target.exists())
            codec.unlink()
            with self.assertRaises(FileNotFoundError):
                fetch(target, source)
            self.assertFalse(target.exists())


@unittest.skipUnless(BASH, "bash is required to exercise install.sh --pack")
class OfflinePackageTests(unittest.TestCase):
    def test_offline_package_contains_board_setup_tools_and_sources(self) -> None:
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        package_name = f"zelux-duck-{version}"
        with tempfile.TemporaryDirectory(prefix="zelux-offline-package-") as tmp:
            component_root = Path(tmp) / "components"
            (component_root / "software/zeluxd").mkdir(parents=True)
            (component_root / "software/systemd").mkdir(parents=True)
            (component_root / "software/systemd/zeluxd.service").write_text(
                "[Unit]\nDescription=test fixture\n", encoding="utf-8"
            )
            env = os.environ.copy()
            env["ZELUX_COMPONENT_ROOT"] = str(component_root)
            env['ZELUX_PYTHON'] = __import__('sys').executable
            from test_robotd_integration import fixture
            robot_sha = fixture(component_root / 'robotd')
            (component_root / 'components.lock.yaml').write_text(
                'robotd: 1.2.3\nrobotd_manifest_sha256: ' + robot_sha + '\n')
            subprocess.run(
                [BASH, str(ROOT / "install.sh"), "--pack-dev"],
                cwd=tmp,
                check=True,
                capture_output=True,
                env=env,
            )
            archive = Path(tmp) / f"{package_name}-dev-arm64.tar.gz"
            self.assertTrue(archive.is_file(), "pack command did not produce the archive")
            with tarfile.open(archive, "r:gz") as bundle:
                names = set(bundle.getnames())
                compiler_mode = bundle.getmember(
                    f"{package_name}/tools/build-pwm-overlays.sh"
                ).mode
                codec_sources = runpy.run_path(str(ROOT / "tools/fetch-orangepi-aic3x.py"))["FILES"]
                for relative, digest in codec_sources.items():
                    with bundle.extractfile(f"{package_name}/vendor-source/{relative}") as stream:
                        self.assertEqual(hashlib.sha256(stream.read()).hexdigest(), digest, relative)
                bundle.extractall(Path(tmp) / "extracted", filter="data")

            # Exercise installation from the unpacked archive, with no checkout nearby.
            unpacked = Path(tmp) / "extracted" / package_name
            stage = unpacked / "tools/stage-d1-audio.py"
            runtime = Path(tmp) / "rootfs/usr/share/zelux/d1-audio"
            subprocess.run([sys.executable, stage, "--output", runtime], check=True)
            listed = subprocess.check_output([sys.executable, stage, "--list"], text=True).splitlines()
            self.assertCountEqual(listed, [p.relative_to(runtime).as_posix()
                                           for p in runtime.rglob("*") if p.is_file()])
            for relative in listed:
                self.assertEqual((runtime / relative).read_bytes(), (unpacked / relative).read_bytes())
            subprocess.run([sys.executable, runtime / "tools/install-orangepi-audio.py", "--help"],
                           cwd=runtime, stdout=subprocess.DEVNULL, check=True)

        required = {
            f"{package_name}/install.sh",
            f"{package_name}/robotd/bin/robotd",
            f"{package_name}/robotd/bin/robotctl",
            f"{package_name}/robotd/lib/libonnxruntime.so",
            f"{package_name}/robotd/systemd/robotd.service",
            f"{package_name}/tools/robotd_component.py",
            f"{package_name}/tools/collect-board-info.py",
            f"{package_name}/tools/prepare-orangepi-uart.py",
            f"{package_name}/tools/prepare-robot-sounds.py",
            f"{package_name}/tools/migrate-board-config.py",
            f"{package_name}/tools/repair-policy-config.py",
            f"{package_name}/tools/prepare-camera.py",
            f"{package_name}/tools/camera-diagnostics.py",
            f"{package_name}/config/camera/imx219-sunxi.modules",
            f"{package_name}/tools/install-orangepi-audio.py",
            f"{package_name}/tools/stage-d1-audio.py",
            f"{package_name}/overlay/usr/local/lib/zelux/hat_audio_deployment.py",
            f"{package_name}/overlay/usr/local/lib/zelux/speaker-routes.json",
            f"{package_name}/overlay/etc/systemd/system/zelux-hat-audio.service",
            f"{package_name}/overlay/etc/systemd/system/zelux-hat-audio.path",
            f"{package_name}/tools/prepare-orangepi-audio.py",
            f"{package_name}/tools/build-orangepi-aic3x.py",
            f"{package_name}/tools/fetch-orangepi-aic3x.py",
            f"{package_name}/device-tree/overlays/sun60i-a733-d1-aic3104.dts",
            f"{package_name}/profiles/hats/elec-rpi-robot-hat-d1.json",
            f"{package_name}/docs/hat-layer-implementation.md",
            f"{package_name}/docs/orangepi-camera.md",
            f"{package_name}/docs/full-release.md",
            f"{package_name}/docs/board-initialization.md",
            f"{package_name}/docs/release-notes-{version}.md",
            f"{package_name}/device-tree/overlays/sun60i-a733-pwm0-pe3.dts",
            f"{package_name}/device-tree/overlays/sun60i-a733-pwm0-pb4.dts",
            f"{package_name}/overlay/etc/systemd/system/zelux-board-init-verify.service",
            f"{package_name}/profiles/hats/rpi-robot-hat.json",
            f"{package_name}/components.lock.yaml",
            f"{package_name}/profiles/boards/radxa-zero3w.json",
            f"{package_name}/profiles/boards/generic-linux.json",
            f"{package_name}/profiles/boards/orangepi-zero3w.json",
            f"{package_name}/overlay/usr/local/lib/zelux/board_profile.py",
            f"{package_name}/tools/build-pwm-overlays.sh",
            f"{package_name}/device-tree/overlays/rk3568-pwm12-m1.dts",
            f"{package_name}/device-tree/overlays/rk3568-pwm13-m1.dts",
            f"{package_name}/overlay/usr/local/sbin/zelux-pwm-setupd",
            f"{package_name}/overlay/usr/local/sbin/zelux-robot-configd",
            f"{package_name}/overlay/usr/local/sbin/zelux-power-deps",
            f"{package_name}/overlay/etc/polkit-1/rules.d/49-zelux.rules",
            f"{package_name}/overlay/etc/polkit-1/localauthority/50-local.d/49-zelux.pkla",
            f"{package_name}/overlay/etc/systemd/system/zelux-robot-configd.service",
            f"{package_name}/overlay/etc/systemd/system/zelux-pwm-setupd.service",
        }
        self.assertTrue(required <= names, f"offline archive is missing: {sorted(required - names)}")
        self.assertTrue(compiler_mode & 0o111, "packaged overlay builder must remain executable")


if __name__ == "__main__":
    unittest.main()
