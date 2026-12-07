import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("d1_audio", ROOT / "tools/install-orangepi-audio.py")
audio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audio)


class AudioInstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("ENV", "STATE", "MODDIR", "KERNEL", "DTBO", "UNIT", "WANTS", "PROGRAM", "CARD"):
            self.enterContext(patch.object(audio, name, self.root / getattr(audio, name).as_posix().lstrip("/")))
        if os.name == "nt":
            # Windows test users may lack SeCreateSymbolicLinkPrivilege. Model the link created by
            # the systemctl fixture, while the Linux suite exercises a real symbolic link.
            class SystemdLink(type(Path())):
                def symlink_to(self, target):
                    self.write_text(str(target))

                def is_symlink(self):
                    return self.is_file()

                def resolve(self):
                    return Path(self.read_text()).resolve()

            self.enterContext(patch.object(audio, "WANTS", SystemdLink(audio.WANTS)))
        audio.ENV.parent.mkdir(parents=True)
        self.before = b"rootdev=keep\r\nuser_overlays=uart pwm   # keep\r\nverbosity=1\r\n"
        audio.ENV.write_bytes(self.before)
        self.calls = []
        self.mix = {"name=Line DAC Playback Volume": "118,118", "name=Right Line Mixer DACR1 Switch": "on"}
        self.boot = self.enterContext(patch.object(audio, "boot_id", return_value="first-boot"))
        self.deps = self.enterContext(patch.object(audio, "dependencies", return_value=True))
        self.runner = self.enterContext(patch.object(audio, "run", side_effect=self.command))
        self.output = self.enterContext(patch.object(audio, "output", side_effect=self.capture))

    def command(self, *args):
        self.calls.append(args)
        if "--output" in args:
            candidate = args[-1]
            candidate.mkdir()
            for name in (*audio.MODULES, audio.DTBO.name):
                (candidate / name).write_bytes(name.encode())
        if args[:2] == ("systemctl", "enable"):
            audio.WANTS.parent.mkdir(parents=True, exist_ok=True)
            audio.WANTS.symlink_to(audio.UNIT)
        if args[0] == "amixer":
            self.assertEqual(args[1:3], ("-c", "aic3104"))
            self.mix[args[-2]] = args[-1]

    def capture(self, *args):
        self.assertEqual(args[:4], ("amixer", "-c", "aic3104", "cget"))
        return "  : values=" + self.mix[args[-1]]

    def test_preserve_crlf_comments_empty_and_missing_overlay_list(self):
        token = audio.OVERLAY.encode()
        for data, want in (
            (b"user_overlays=\n", b"user_overlays=" + token + b"\n"),
            (b"user_overlays=uart\r\n", b"user_overlays=uart " + token + b"\r\n"),
            (b"verbosity=1", b"verbosity=1\nuser_overlays=" + token + b"\n"),
            (self.before, self.before.replace(b"uart pwm", b"uart pwm " + token)),
        ):
            result = audio.overlay_env(data, True)
            self.assertEqual(result, want)
            self.assertEqual(audio.overlay_env(result, True), result)
        with self.assertRaisesRegex(ValueError, "Multiple"):
            audio.overlay_env(b"user_overlays=x\nuser_overlays=y\n", True)

    def test_install_pending_boot_persistence_and_rollback(self):
        self.assertTrue(audio.prepare(False, False))
        self.assertEqual((audio.STATE / "armbianEnv.txt").read_bytes(), self.before)
        self.assertIn(("depmod", "-a", audio.RELEASE), self.calls)
        self.assertIn(("modprobe", "snd_soc_tlv320aic3x_i2c"), self.calls)
        self.calls.clear()
        self.assertTrue(audio.prepare(False, False))
        self.assertFalse(self.calls)
        self.boot.return_value = "next-boot"
        with self.assertRaisesRegex(ValueError, "missing after reboot"):
            audio.prepare(False, False)
        audio.CARD.mkdir(parents=True)
        self.assertFalse(audio.prepare(False, False))
        self.assertEqual(self.mix["name=Right Line Mixer DACR1 Switch"], "on")
        self.assertEqual(self.mix["name=Line DAC Playback Volume"], "118,118")
        self.assertEqual(self.mix["name=PCM Playback Volume"], "106,106")
        self.assertEqual(self.calls[-1], ("alsactl", "store", "aic3104"))
        self.calls.clear()
        self.mix["name=Line Playback Switch"] = "off,off"
        audio.prepare(False, False)
        self.assertFalse(self.calls)
        self.assertEqual(self.mix["name=Line Playback Switch"], "off,off")
        audio.rollback()
        self.assertEqual(audio.ENV.read_bytes(), self.before)
        self.assertFalse(any(path.exists() for path in audio.managed_paths()))
        self.assertFalse(audio.WANTS.exists())

    def test_pending_state_does_not_need_build_toolchain(self):
        audio.prepare(False, False)
        self.deps.reset_mock()
        audio.prepare(True, True)
        self.deps.assert_not_called()

    def test_rollback_keeps_later_boot_edits_and_refuses_changed_payload(self):
        audio.prepare(False, False)
        updated = audio.ENV.read_bytes().replace(b"uart pwm", b"uart pwm custom") + b"new=42\r\n"
        audio.ENV.write_bytes(updated)
        audio.DTBO.write_bytes(b"changed elsewhere")
        with self.assertRaisesRegex(ValueError, "modified"):
            audio.rollback()
        self.assertEqual(audio.ENV.read_bytes(), updated)
        audio.DTBO.write_bytes(audio.DTBO.name.encode())
        audio.rollback()
        self.assertIn(b"uart pwm custom", audio.ENV.read_bytes())
        self.assertIn(b"new=42\r\n", audio.ENV.read_bytes())
        self.assertNotIn(audio.OVERLAY.encode(), audio.ENV.read_bytes())

    def test_failed_modprobe_rolls_back_before_boot_change(self):
        def fail(*args):
            if args[0] == "modprobe":
                raise subprocess.CalledProcessError(1, args)
            self.command(*args)
        self.runner.side_effect = fail
        with self.assertRaises(subprocess.CalledProcessError):
            audio.prepare(False, False)
        self.assertEqual(audio.ENV.read_bytes(), self.before)
        self.assertFalse((audio.STATE / "installed.json").exists())
        self.assertFalse(any(path.exists() for path in audio.managed_paths()))

    def test_removal_during_build_or_module_loading_cannot_enable_overlay(self):
        for stop_at in ("--output", "modprobe"):
            with self.subTest(stop_at=stop_at):
                selected = True
                def run(*args):
                    nonlocal selected
                    self.command(*args)
                    if stop_at in args:
                        selected = False
                def guard():
                    if not selected:
                        raise ValueError("D1 removed")
                self.runner.side_effect = run
                with self.assertRaisesRegex(ValueError, "D1 removed"):
                    audio.prepare(False, False, guard)
                self.assertEqual(audio.ENV.read_bytes(), self.before)
                self.assertFalse((audio.STATE / "installed.json").exists())
                self.assertFalse(any(path.exists() for path in audio.managed_paths()))

    def test_interrupted_install_is_recovered_before_retry(self):
        audio.prepare(False, False)
        journal = audio.STATE / "installed.json"
        record = json.loads(journal.read_text())
        record["phase"] = "preparing"
        journal.write_text(json.dumps(record))
        audio.ENV.write_bytes(self.before)
        audio.WANTS.unlink()
        audio.UNIT.unlink()
        self.assertTrue(audio.prepare(False, False))
        self.assertTrue(audio.WANTS.is_symlink())
        self.assertEqual(json.loads(journal.read_text())["phase"], "installed")

    def test_power_loss_after_env_commit_can_complete_with_live_card(self):
        audio.prepare(False, False)
        self.boot.return_value = "next-boot"
        audio.CARD.mkdir(parents=True)
        journal = audio.STATE / "installed.json"
        record = json.loads(journal.read_text())
        record["phase"] = "preparing"
        journal.write_text(json.dumps(record))
        self.assertFalse(audio.prepare(False, False))
        self.assertEqual(json.loads(journal.read_text())["phase"], "installed")
        self.assertTrue(audio.DTBO.exists())

    def test_preview_and_existing_manual_install(self):
        audio.prepare(True, False)
        self.assertNotIn("--output", str(self.calls))
        self.assertFalse(audio.STATE.exists())
        self.assertEqual(audio.ENV.read_bytes(), self.before)
        self.calls.clear()
        audio.CARD.mkdir(parents=True)
        self.assertFalse(audio.prepare(False, False))
        self.deps.assert_called_with(False, False, False)
        self.assertFalse(self.calls)
        self.assertFalse(audio.STATE.exists())

    def test_unconfigured_legacy_mixer_is_repaired(self):
        audio.CARD.mkdir(parents=True)
        self.mix["name=Line DAC Playback Volume"] = "0,0"
        self.assertFalse(audio.prepare(False, False))
        self.assertEqual(self.mix["name=Line DAC Playback Volume"], "118,118")
        self.assertEqual(self.mix["name=Line Playback Switch"], "on,on")
        self.assertEqual(self.calls[-1], ("alsactl", "store", "aic3104"))
        self.assertFalse(audio.STATE.exists())

    def test_mixer_readback_failure_retains_first_boot_retry(self):
        audio.prepare(False, False)
        audio.CARD.mkdir(parents=True)
        self.output.return_value = "  : values=broken"
        self.output.side_effect = None
        with self.assertRaisesRegex(ValueError, "did not accept"):
            audio.initialize_mixer()
        self.assertFalse((audio.STATE / "mixer.done").exists())
        self.assertNotIn(("alsactl", "store", "aic3104"), self.calls)


class DependencyTests(unittest.TestCase):
    def test_dry_run_and_offline_only_query_matching_image(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(audio, "KERNEL", Path(tmp)), \
                patch.object(shutil, "which", return_value=None), patch.object(audio, "run") as run, \
                patch.object(audio, "output", side_effect=[f"/boot/vmlinuz-{audio.RELEASE}", "1.2.3"] * 2):
            self.assertFalse(audio.dependencies(True, True, False))
            with self.assertRaisesRegex(ValueError, "listed packages"):
                audio.dependencies(True, False, True)
            run.assert_not_called()

    def test_header_package_pinned_and_kernel_upgrade_rejected(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(audio, "KERNEL", Path(tmp)), \
                patch.object(shutil, "which", return_value="/bin/tool"), patch.object(audio, "run") as run, \
                patch.object(audio, "output", side_effect=[f"/boot/vmlinuz-{audio.RELEASE}", "1.2.3",
                                                          "Inst linux-image-vendor-sun60iw2 (new)"]) as output:
            with self.assertRaisesRegex(ValueError, "would change linux-image"):
                audio.dependencies(True, False, False)
            self.assertIn("linux-headers-vendor-sun60iw2=1.2.3", output.call_args.args)
            run.assert_called_once_with("apt-get", "update")


class CommandTests(unittest.TestCase):
    def test_installer_dispatches_standalone_preview_and_rollback(self):
        bash = Path("C:/Program Files/Git/bin/bash.exe") if os.name == "nt" else Path("/bin/bash")
        if not bash.is_file():
            self.skipTest("Bash unavailable")
        env = {**os.environ, "ZELUX_PYTHON": "echo"}
        for args, flags in ((["--prepare-audio", "--offline", "--dry-run"], ["--dry-run", "--no-deps"]),
                            (["--rollback-audio", "--dry-run"], ["--dry-run", "--rollback"])):
            command = subprocess.run([bash, "install.sh", *args], cwd=ROOT, env=env, capture_output=True)
            self.assertEqual(command.returncode, 0, command.stderr)
            self.assertEqual(command.stdout.decode().strip().split("install-orangepi-audio.py ")[1].split(), flags)

    def test_reboot_requires_both_explicit_flags(self):
        for flags in (["--reboot"], ["--servo-power-disconnected"], ["--dry-run", "--reboot", "--servo-power-disconnected"]):
            result = subprocess.run([sys.executable, audio.__file__, *flags], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"must be used together", result.stderr)


if __name__ == "__main__":
    unittest.main()
