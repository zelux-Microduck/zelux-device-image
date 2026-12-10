"""Exercise host power provisioning without apt, polkit or host power calls."""
import configparser
import importlib.machinery
import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_offline_package import BASH


ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "overlay"
loader = importlib.machinery.SourceFileLoader("power_deps", str(OVERLAY / "usr/local/sbin/zelux-power-deps"))
deps = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(deps)


class HostPowerProvisioningTests(unittest.TestCase):
    def setUp(self):
        self.files = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.files)

    def test_rules_alone_cannot_satisfy_preflight(self):
        authority = self.root / deps.AUTHORITY
        authority.parent.mkdir(parents=True)
        authority.touch()
        self.assertFalse(deps.installed(self.root))
        for path in deps.DAEMONS:
            with self.subTest(path=path):
                daemon = self.root / path
                daemon.parent.mkdir(parents=True, exist_ok=True)
                daemon.touch(mode=0o755)
                self.assertTrue(deps.installed(self.root))
                daemon.unlink()

    def test_installed_or_check_only_or_offline_without_archives_never_runs_apt(self):
        run = Mock()
        with patch.object(deps, "installed", return_value=True):
            for mode in ("install", "offline", "check"):
                deps.provision(mode, self.root, run)
        with patch.object(deps, "installed", return_value=False):
            for mode in ("offline", "check"):
                with self.assertRaises(ValueError):
                    deps.provision(mode, self.root, run)
        run.assert_not_called()

    def test_local_bundle_handles_offline_and_firstboot_without_external_sources(self):
        archives = [self.root / "library.deb", self.root / "polkit.deb"]
        for archive in archives:
            archive.touch()
        for mode in ("install", "offline"):
            with self.subTest(mode=mode), patch.object(deps, "installed", side_effect=[False, True]):
                run = Mock()
                deps.provision(mode, self.root, run)
                run.assert_called_once()
                cmd = run.call_args.args[0]
                self.assertIn("Dir::Etc::sourcelist=/dev/null", cmd)
                self.assertIn("Dir::Etc::sourceparts=-", cmd)
                self.assertTrue(any(arg.startswith("Dir::State::lists=") for arg in cmd))
                self.assertIn("Dir::Cache::srcpkgcache=", cmd)
                self.assertIn("Dir::Cache::pkgcache=", cmd)
                self.assertNotIn("--no-download", cmd)
                self.assertIn("--no-remove", cmd)
                self.assertEqual(cmd[cmd.index("install") + 1:], list(map(str, archives)))

    def test_firstboot_selects_available_distribution_package_and_checks_install(self):
        for expected in ("polkitd", "policykit-1"):
            commands = []
            def run(cmd, **kwargs):
                commands.append(cmd)
                candidate = "1.0" if cmd[-1] == expected else "(none)"
                return subprocess.CompletedProcess(cmd, 0, stdout=f"  Candidate: {candidate}\n")
            with self.subTest(expected=expected), patch.object(deps, "installed", side_effect=[False, True]):
                deps.provision("install", self.root, run)
            self.assertEqual(commands[0][-1], "update")
            self.assertEqual(commands[-1][-2:], ["install", expected])
        with patch.object(deps, "installed", return_value=False), self.assertRaises(ValueError):
            deps.provision("install", self.root, run)

    def test_legacy_and_modern_policy_only_authorize_the_same_user_and_actions(self):
        policy = OVERLAY / "etc/polkit-1"
        rules = (policy / "rules.d/49-zelux.rules").read_text("utf-8")
        pkla = configparser.ConfigParser()
        pkla.read(policy / "localauthority/50-local.d/49-zelux.pkla", encoding="utf-8")
        section = pkla["ZELUX Studio host power"]
        expected = {"org.freedesktop.login1." + action for action in
                    ("reboot", "power-off", "reboot-multiple-sessions", "power-off-multiple-sessions")}
        self.assertEqual(set(section["Action"].split(";")), expected)
        self.assertEqual(set(re.findall(r'"(org\.[^"]+)"', rules)), expected)
        self.assertEqual(section["Identity"], "unix-user:zelux")
        self.assertIn('subject.user !== "zelux"', rules)

    @unittest.skipUnless(BASH, "bash required for installer option checks")
    def test_installer_uses_requested_mode_and_can_continue_without_authority(self):
        install = (ROOT / "install.sh").read_text("utf-8")
        function = re.search(r"^prepare_power_authority\(\) \{.*?^\}", install, re.M | re.S).group()
        stub = """
set -eu
warn() { echo "warning"; }
python3() { echo "mode=$2"; return 1; }
SRC_OVERLAY=fixture
"""
        for dry_run, deps_on, offline, expected in ((1, 1, 0, "check"), (0, 0, 1, "check"),
                                                    (0, 1, 1, "offline"), (0, 1, 0, "install")):
            with self.subTest(mode=expected):
                script = f"{stub}\n{function}\nDRY_RUN={dry_run} DO_DEPS={deps_on} OFFLINE={offline} prepare_power_authority\necho continued"
                result = subprocess.run([BASH, "-c", script], check=True, capture_output=True, text=True)
                self.assertEqual(result.stdout.splitlines(), [f"mode={expected}", "warning", "continued"])

    @unittest.skipUnless(BASH, "bash required for first boot check")
    def test_firstboot_continues_even_if_the_background_installer_cannot_start(self):
        firstboot = (OVERLAY / "usr/local/bin/zelux-firstboot").read_text("utf-8")
        block = re.search(r'^if \[ "\$\{ZELUX_FIRSTBOOT_SKIP_POWER_DEPS.*?^fi$', firstboot, re.M | re.S)
        self.assertLess(firstboot.index('} > "$FLAG"'), block.start())
        stub = """
set -eu
python3() { return 1; }
diag() { echo "$1"; }
warn() { echo "warning"; }
systemd-run() { echo "$*"; return 1; }
"""
        script = stub + block.group() + "\necho continued"
        result = subprocess.run([BASH, "-c", script], check=True, capture_output=True, encoding="utf-8")
        self.assertIn("--no-block", result.stdout)
        self.assertIn("sudo /usr/local/sbin/zelux-power-deps install", result.stdout)
        self.assertEqual(result.stdout.splitlines()[-2:], ["warning", "continued"])
        result = subprocess.run([BASH, "-c", "ZELUX_FIRSTBOOT_SKIP_POWER_DEPS=1\n" + script],
                                check=True, capture_output=True, text=True)
        self.assertEqual(result.stdout.splitlines(), ["continued"])

    def test_application_update_does_not_require_optional_os_power_dependency(self):
        update = (OVERLAY / "usr/local/bin/zelux-update").read_text("utf-8")
        self.assertNotIn("zelux-power-deps", update)
        install = (ROOT / "install.sh").read_text("utf-8")
        self.assertLess(install.index("\n    install_files\n"), install.index("\n    prepare_power_authority\n"))
        self.assertIn("ZELUX_FIRSTBOOT_SKIP_POWER_DEPS=1", install)
        for name in ("build-image.sh", "build-from-armbian.sh"):
            builder = (ROOT / name).read_text("utf-8")
            self.assertIn("usr/local/sbin/zelux-power-deps", builder)
            self.assertIn("/etc/zelux/image-firstboot.enabled", builder)


if __name__ == "__main__":
    unittest.main()
