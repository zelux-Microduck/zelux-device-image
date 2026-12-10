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
        if args[0] == "dtc":
            args[args.index("-o") + 1].write_bytes(b"new vendor dtbo")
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

    def legacy_install(self):
        audio.prepare(False, False)
        self.boot.return_value = "boot-running-legacy"
        audio.CARD.mkdir(parents=True)
        audio.initialize_mixer()
        journal = audio.STATE / "installed.json"
        record = json.loads(journal.read_text())
        del record["overlay_source"]
        journal.write_text(json.dumps(record))
        self.enterContext(patch.object(audio, "LEGACY_DTBO_SHA", record["files"][audio.DTBO.name]))
        self.calls.clear()
        self.deps.reset_mock()
        return journal

    def test_registered_legacy_upgrade_preserves_modules_mixer_and_original_rollback(self):
        journal = self.legacy_install()
        before = {p: p.read_bytes() for p in [*audio.managed_paths(), audio.ENV,
                  audio.STATE / "armbianEnv.txt", audio.STATE / "mixer.done"] if p != audio.DTBO}
        self.mix["name=Line Playback Switch"] = "off,off"
        self.assertTrue(audio.prepare(True, True))
        self.assertFalse(self.calls)
        self.assertTrue(audio.prepare(False, True))
        self.deps.assert_called_with(False, False, True, overlay_only=True)
        self.assertEqual([c[0] for c in self.calls], ["dtc"])
        self.assertEqual(audio.DTBO.read_bytes(), b"new vendor dtbo")
        self.assertEqual(json.loads(journal.read_text())["files"][audio.DTBO.name], audio.digest(b"new vendor dtbo"))
        self.calls.clear()
        self.assertTrue(audio.prepare(False, True))
        self.boot.return_value = "boot-running-upgrade"
        with patch.object(audio, "duplex_pins_loaded", return_value=False), self.assertRaisesRegex(ValueError, "not loaded"):
            audio.prepare(False, True)
        with patch.object(audio, "duplex_pins_loaded", return_value=True):
            self.assertFalse(audio.prepare(False, True))
        self.assertFalse(self.calls)
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertEqual(self.mix["name=Line Playback Switch"], "off,off")
        audio.rollback()
        self.assertEqual(audio.ENV.read_bytes(), self.before)
        self.assertFalse(audio.DTBO.exists())

    def test_overlay_upgrade_recovers_before_or_after_atomic_replacement(self):
        journal = self.legacy_install()
        original_record = journal.read_bytes()
        original_blob = audio.DTBO.read_bytes()
        for after in (False, True):
            with self.subTest(after=after):
                journal.write_bytes(original_record)
                audio.DTBO.write_bytes(original_blob)
                write = audio.atomic_write
                def interrupt(path, data, *args):
                    if path == audio.DTBO:
                        if after:
                            write(path, data, *args)
                        raise OSError("power lost")
                    write(path, data, *args)
                with patch.object(audio, "atomic_write", side_effect=interrupt), self.assertRaisesRegex(OSError, "power"):
                    audio.prepare(False, True)
                self.assertIn("overlay_update", json.loads(journal.read_text()))
                self.assertTrue(audio.prepare(False, True))
                self.assertNotIn("overlay_update", json.loads(journal.read_text()))
                self.assertEqual(audio.DTBO.read_bytes(), b"new vendor dtbo")

    def test_unknown_recorded_overlay_and_changed_selection_are_not_overwritten(self):
        journal = self.legacy_install()
        before = audio.DTBO.read_bytes()
        old_record = journal.read_bytes()
        with patch.object(audio, "LEGACY_DTBO_SHA", "unrecognized"), self.assertRaisesRegex(ValueError, "Unknown"):
            audio.prepare(False, True)
        def removed():
            raise ValueError("D1 removed")
        with self.assertRaisesRegex(ValueError, "removed"):
            audio.prepare(False, True, removed)
        self.assertEqual(audio.DTBO.read_bytes(), before)
        self.assertEqual(journal.read_bytes(), old_record)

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
