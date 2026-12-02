"""No real services, apt, partitions or reboot in provisioning regressions."""
import importlib.machinery
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader("runtime_launcher", str(ROOT / "overlay/usr/local/bin/zeluxd-run"))
spec = importlib.util.spec_from_loader(loader.name, loader)
launcher = importlib.util.module_from_spec(spec)
loader.exec_module(launcher)


class RuntimeProvisioningTests(unittest.TestCase):
    def test_broken_venv_falls_back_to_verified_system_runtime(self):
        with patch.object(launcher, "deps_missing", side_effect=[RuntimeError("partial venv"), []]) as probe:
            self.assertEqual(launcher.pick_python(), "/usr/bin/python3")
            self.assertEqual(probe.call_count, 2)

    def test_no_usable_runtime_fails_closed(self):
        with patch.object(launcher, "deps_missing", side_effect=RuntimeError("bad imports")):
            self.assertEqual(launcher.main(["--python"]), launcher.EX_CONFIG)

    def test_subprocess_failure_is_not_empty_missing_list(self):
        for result in (OSError("no executable"), subprocess.TimeoutExpired("python", 30),
                       subprocess.CompletedProcess([], 1, "", "broken shared library")):
            with self.subTest(result=result):
                kwargs = {"side_effect": result} if isinstance(result, Exception) else {"return_value": result}
                with patch("subprocess.run", **kwargs), self.assertRaises(RuntimeError):
                    launcher.deps_missing("broken-python")

    def test_probe_uses_same_target_library_path_as_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pylibs").mkdir()
            with patch.object(launcher, "OPT_ROOT", root), patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
                self.assertEqual(launcher.deps_missing("python"), [])
                self.assertTrue(run.call_args.kwargs["env"]["PYTHONPATH"].startswith(str(root / "pylibs")))

    def test_real_subprocess_validates_core_versions_and_websocket_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "pylibs"
            lib.mkdir()
            for relative, content in {
                "fastapi.py": "", "uvicorn.py": "", "websockets.py": "", "wsproto.py": "raise ImportError('not installed')",
                "cryptography/__init__.py": "", "cryptography/hazmat/__init__.py": "",
                "cryptography/hazmat/primitives/__init__.py": "",
                "cryptography/hazmat/primitives/asymmetric/__init__.py": "",
                "cryptography/hazmat/primitives/asymmetric/ed25519.py": "class Ed25519PublicKey: pass\n",
            }.items():
                path = lib / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            for name, version in (("fastapi", "0.110.0"), ("uvicorn", "0.27.0"), ("cryptography", "42.0.0")):
                path = lib / (name + ".dist-info/METADATA")
                path.parent.mkdir()
                path.write_text(f"Name: {name}\nVersion: {version}\n")
            with patch.object(launcher, "OPT_ROOT", root):
                self.assertEqual(launcher.deps_missing(sys.executable), [])
                (lib / "websockets.py").write_text("raise ImportError('bad websocket backend')")
                with self.assertRaisesRegex(RuntimeError, "WebSocket"):
                    launcher.deps_missing(sys.executable)
                (lib / "websockets.py").write_text("")
                (lib / "fastapi.dist-info/METADATA").write_text("Name: fastapi\nVersion: 0.100.0\n")
                with self.assertRaisesRegex(RuntimeError, "too old"):
                    launcher.deps_missing(sys.executable)

    def test_firstboot_ordering_has_no_synchronous_agent_wait(self):
        script = (ROOT / "overlay/usr/local/bin/zelux-firstboot").read_text("utf-8")
        unit = (ROOT / "overlay/etc/systemd/system/zelux-firstboot.service").read_text("utf-8")
        self.assertIn("Before=zeluxd.service", unit)
        self.assertIn("systemctl --no-block restart zeluxd", script)
        self.assertNotIn("systemctl restart zeluxd", script)
        self.assertNotIn("ss -lnt", script)
        self.assertIn("ConditionPathExists=/etc/zelux/image-firstboot.enabled", unit)
        self.assertNotIn("network-online.target", unit)
        agent = (ROOT / "overlay/etc/systemd/system/zeluxd.service").read_text("utf-8")
        self.assertNotIn("zelux-firstboot.service", agent)
        agent_unit = ROOT.parent / "zelux-device-agent/software/systemd/zelux-firstboot.service"
        if agent_unit.exists():
            self.assertEqual(unit, agent_unit.read_text("utf-8"))

    def test_incremental_install_never_enables_full_firstboot_by_default(self):
        script = (ROOT / "install.sh").read_text("utf-8")
        self.assertIn("DO_FIRSTBOOT=0", script)
        self.assertIn("--image-firstboot) DO_FIRSTBOOT=1", script)
        self.assertIn('if [ "$u" = "zelux-firstboot" ] && [ "$DO_FIRSTBOOT" -eq 0 ]; then continue; fi', script)
        self.assertIn("    run_firstboot\n    enable_services", script)
        self.assertIn("ZELUX_FIRSTBOOT_START_AGENT=0 /usr/local/bin/zelux-firstboot", script)
        for builder in ("build-image.sh", "build-from-armbian.sh"):
            self.assertIn("/etc/zelux/image-firstboot.enabled", (ROOT / builder).read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
