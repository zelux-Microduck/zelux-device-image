"""Full system initialization is tested against a fake systemd/fuser, never real hardware."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import test_board_uart_preparation as fixture

uart = fixture.uart


class FakeSystem:
    def __init__(self):
        self.calls = []
        self.fail = None
        self.extra_owners = []
        self.services = {"robotd.service": self.status("disabled", "inactive", "0")}
        for i, name in enumerate(uart.GETTYS):
            self.services[name] = self.status("enabled", "active", str(300 + i))

    @staticmethod
    def status(enabled, active, pid):
        return {"LoadState": "loaded", "UnitFileState": enabled, "ActiveState": active, "MainPID": pid}

    def __call__(self, arguments):
        args = tuple(arguments)
        self.calls.append(args)
        if self.fail and args[:len(self.fail)] == self.fail:
            return SimpleNamespace(returncode=1, stdout="", stderr="injected failure")
        if args[:2] == ("systemctl", "show"):
            value = self.services[args[2]]
            return SimpleNamespace(returncode=1 if value["LoadState"] == "not-found" else 0,
                                   stdout="\n".join(k + "=" + v for k, v in value.items()), stderr="")
        if args[:3] == ("systemctl", "mask", "--now"):
            self.services[args[3]] = self.status("masked", "inactive", "0")
        elif args == ("fuser", "/dev/ttyS0"):
            owners = self.extra_owners + [int(self.services[n]["MainPID"]) for n in uart.GETTYS
                                          if self.services[n]["MainPID"] != "0"]
            return SimpleNamespace(returncode=0 if owners else 1,
                                   stdout=" ".join(map(str, owners)), stderr="")
        elif args not in (("systemctl", "daemon-reload"), ("systemctl", "enable", uart.VERIFY_UNIT),
                          ("systemctl", "--no-block", "reboot")):
            raise AssertionError("unexpected command: " + str(args))
        return SimpleNamespace(returncode=0, stdout="", stderr="")


class BoardInitializationTests(unittest.TestCase):
    def setUp(self):
        fixture.UartPreparationTests.setUp(self)
        self.system = FakeSystem()
        self.put("proc/cmdline", "console=ttyS0,115200 console=tty1 earlyprintk=sunxi-uart,0x02500000")
        self.put("sys/class/tty/console/active", "ttyS0 tty1")
        self.put("proc/sys/kernel/random/boot_id", "test-boot-A")
        self.put("dev/ttyS0", "NOT A REAL DEVICE; MUST NOT BE OPENED")
        # Compilation has separate real-dtc tests; systemd workflow remains hermetic.
        compiler = patch.object(uart, "compile_uart_overlay", return_value=b"fixture-dtbo")
        self.compiler = compiler.start()
        self.addCleanup(compiler.stop)

    def put(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")

    def snapshot(self):
        return fixture.UartPreparationTests.snapshot(self)

    def prepare(self):
        return uart.prepare_system(self.root, True, self.system)

    def simulate_reboot(self):
        self.put("proc/cmdline", "console=tty1 root=not-printed")
        self.put("sys/class/tty/console/active", "tty1")
        self.put("proc/sys/kernel/random/boot_id", "test-boot-B")
        write_uart_hardware(self.root)

    def test_requires_physical_confirmation_before_any_operation(self):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "power is disconnected"):
            uart.prepare_system(self.root, False, self.system)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.system.calls, [])

    def test_active_robot_or_unknown_uart_owner_refuses_before_writes(self):
        before = self.snapshot()
        self.system.services["robotd.service"] = self.system.status("enabled", "active", "555")
        with self.assertRaisesRegex(ValueError, "already be stopped"):
            self.prepare()
        self.assertEqual(before, self.snapshot())
        self.system.services["robotd.service"] = self.system.status("disabled", "inactive", "0")
        self.system.extra_owners = [987]
        with self.assertRaisesRegex(ValueError, "other than getty"):
            self.prepare()
        self.assertEqual(before, self.snapshot())

    def test_first_run_backs_up_masks_and_registers_but_does_not_reboot(self):
        original = self.env.read_bytes()
        state = self.prepare()
        self.assertEqual(state["status"], "pending_reboot")
        self.assertFalse(state["verification"]["ready_for_servo"])
        self.assertEqual(Path(state["backup"]).read_bytes(), original)
        self.assertEqual(state["getty_before"][uart.GETTYS[0]]["UnitFileState"], "enabled")
        self.assertEqual((self.root / "etc/systemd/system" / uart.VERIFY_UNIT).read_text(), uart.SERVICE_TEXT)
        self.assertIn(b"ZELUX_BOARD_INIT_TOOL_V1", (self.root / uart.PROGRAM).read_bytes())
        self.assertNotIn(("systemctl", "--no-block", "reboot"), self.system.calls)
        self.assertEqual(self.system.services["robotd.service"]["ActiveState"], "inactive")
        self.assertEqual((self.root / "dev/ttyS0").read_text(), "NOT A REAL DEVICE; MUST NOT BE OPENED")

    def test_retry_preserves_original_backup(self):
        first = self.prepare()
        second = self.prepare()
        self.assertEqual(first["backup"], second["backup"])
        self.assertEqual(len(list((self.root / uart.STATE).parent.glob("backups/*"))), 1)
        self.assertEqual(second["getty_before"][uart.GETTYS[0]]["UnitFileState"], "enabled")

    def test_failure_persists_phase_and_retry_completes_without_reboot(self):
        self.system.fail = ("systemctl", "mask", "--now", uart.GETTYS[1])
        with self.assertRaisesRegex(ValueError, "no reboot requested"):
            self.prepare()
        state = uart.load_state(self.root)
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["phase"], "boot_environment_written")
        self.system.fail = None
        retry = self.prepare()
        self.assertEqual(retry["status"], "pending_reboot")
        self.assertEqual(retry["backup"], state["backup"])

    def test_post_boot_verification_is_recorded_and_read_only_check_does_not_write(self):
        self.prepare()
        self.simulate_reboot()
        before = self.snapshot()
        report = uart.verify_runtime(self.root, self.system)
        self.assertTrue(report["ready_for_servo"])
        self.assertEqual(before, self.snapshot())
        state = uart.record_verification(self.root, self.system)
        self.assertEqual(state["status"], "verified")
        self.assertEqual(state["initial_boot_id"], "test-boot-A")
        self.assertEqual(state["verification"]["boot_id"], "test-boot-B")
        self.assertNotIn("root=not-printed", json.dumps(state))

    def test_already_prepared_board_does_not_reboot(self):
        self.env.write_bytes(uart.plan(self.root)[2])
        self.simulate_reboot()
        for name in uart.GETTYS:
            self.system.services[name] = self.system.status("masked", "inactive", "0")
        state = self.prepare()
        self.assertEqual(state["status"], "verified")
        self.assertFalse(uart.request_reboot(self.root, state, self.system))
        self.assertNotIn(("systemctl", "--no-block", "reboot"), self.system.calls)

    def test_reboot_is_explicit_and_failed_request_is_recorded(self):
        state = self.prepare()
        self.system.fail = ("systemctl", "--no-block", "reboot")
        with self.assertRaises(ValueError):
            uart.request_reboot(self.root, state, self.system)
        self.assertFalse(uart.load_state(self.root)["reboot_requested"])
        self.system.fail = None
        self.assertTrue(uart.request_reboot(self.root, state, self.system))
        self.assertTrue(uart.load_state(self.root)["reboot_requested"])

    def test_reboot_refuses_a_late_robot_start(self):
        state = self.prepare()
        self.system.services["robotd.service"] = self.system.status("enabled", "active", "555")
        with self.assertRaisesRegex(ValueError, "became active"):
            uart.request_reboot(self.root, state, self.system)
        self.assertNotIn(("systemctl", "--no-block", "reboot"), self.system.calls)

    def test_late_uart_owner_and_missing_fuser_are_not_reported_ready(self):
        self.prepare()
        self.simulate_reboot()
        self.system.extra_owners = [888]
        result = uart.record_verification(self.root, self.system)
        self.assertEqual(result["status"], "verification_failed")
        self.assertFalse(result["verification"]["checks"]["uart_unoccupied"])
        self.system.fail = ("fuser",)
        with self.assertRaisesRegex(ValueError, "cannot determine"):
            uart.record_verification(self.root, self.system)
        self.assertEqual(uart.load_state(self.root)["status"], "verification_failed")
        self.assertFalse(uart.load_state(self.root)["verification"]["ready_for_servo"])

    def test_failed_recheck_never_keeps_an_old_success_report(self):
        self.prepare()
        self.simulate_reboot()
        self.assertEqual(uart.record_verification(self.root, self.system)["status"], "verified")
        self.system.fail = ("fuser",)
        with self.assertRaises(ValueError):
            uart.record_verification(self.root, self.system)
        self.assertFalse(uart.load_state(self.root)["verification"]["ready_for_servo"])

    def test_unmanaged_unit_and_external_environment_edits_are_preserved(self):
        self.put("etc/systemd/system/" + uart.VERIFY_UNIT, "# custom service")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "unmanaged"):
            self.prepare()
        self.assertEqual(before, self.snapshot())
        self.put("etc/systemd/system/" + uart.VERIFY_UNIT, uart.SERVICE_TEXT)
        self.prepare()
        self.env.write_bytes(self.env.read_bytes() + b"verbosity=9\n")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "unfinished transaction"):
            self.prepare()
        self.assertEqual(before, self.snapshot())

    def test_preview_cli_still_read_only_and_staged_root_cannot_control_host(self):
        before = self.snapshot()
        script = str(fixture.ROOT / "tools/prepare-orangepi-uart.py")
        result = subprocess.run([sys.executable, script, "--root", str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["mode"], "preview")
        result = subprocess.run([sys.executable, script, "--root", str(self.root), "--apply",
                                 "--servo-power-disconnected", "--reboot"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(before, self.snapshot())

    def test_missing_robotd_service_is_valid_before_runtime_installation(self):
        self.system.services["robotd.service"] = {"LoadState": "not-found", "UnitFileState": "",
                                                  "ActiveState": "inactive", "MainPID": "0"}
        self.assertEqual(self.prepare()["status"], "pending_reboot")


def write_uart_hardware(root, pins=b"PB9\0PB10\0", rate=48000000):
    tree = root / "proc/device-tree"
    uart_path = "/soc@3000000/uart@2500000"
    active_path = "/soc@3000000/pinctrl@2000000/uart0_pins@0"
    sleep_path = "/soc@3000000/pinctrl@2000000/uart0_pins@1"
    values = {
        "__symbols__/uart0": uart_path.encode() + b"\0",
        "__symbols__/uart1": b"/soc@3000000/uart@2501000\0",
        "soc@3000000/uart@2501000/clock-frequency": (48000000).to_bytes(4, "big"),
        uart_path[1:] + "/clock-frequency": (48000000).to_bytes(4, "big"),
        "__symbols__/uart0_pins_active": active_path.encode() + b"\0",
        "__symbols__/uart0_pins_sleep": sleep_path.encode() + b"\0",
        uart_path[1:] + "/status": b"okay\0",
        uart_path[1:] + "/pinctrl-names": b"default\0sleep\0",
        uart_path[1:] + "/pinctrl-0": bytes.fromhex("00000037"),
        uart_path[1:] + "/pinctrl-1": bytes.fromhex("00000038"),
        active_path[1:] + "/phandle": bytes.fromhex("00000037"),
        sleep_path[1:] + "/phandle": bytes.fromhex("00000038"),
        active_path[1:] + "/pins": pins,
        sleep_path[1:] + "/pins": pins,
        active_path[1:] + "/function": b"uart0\0",
        sleep_path[1:] + "/function": b"gpio_in\0",
    }
    for name, value in values.items():
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)
    for name, text in {
        "pinctrl/2000000.pinctrl/pinmux-pins":
            "pin 41 (PB9): device 2500000.uart function uart0 group PB9\n"
            "pin 42 (PB10): device 2500000.uart function uart0 group PB10\n",
        "clk/clk_summary": f"apb-uart 1 1 0 {rate} 0 0\n uart0 0 0 0 {rate} 0 0\n",
    }.items():
        path = root / "sys/kernel/debug" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


class UartHardwareRegressionTests(unittest.TestCase):
    setUp = BoardInitializationTests.setUp
    put = BoardInitializationTests.put
    snapshot = BoardInitializationTests.snapshot
    prepare = BoardInitializationTests.prepare
    simulate_reboot = BoardInitializationTests.simulate_reboot

    def test_r1_failed_transaction_upgrades_without_overwriting_old_artifact(self):
        original = self.env.read_text()
        legacy_env = original.replace("user_overlays=existing", "user_overlays=existing " + uart.LEGACY_UART_OVERLAY)
        self.env.write_text(legacy_env)
        import hashlib
        old_hash = hashlib.sha256(self.env.read_bytes()).hexdigest()
        uart.save_state(self.root, {"schema": "zelux.board-initialization/v1", "status": "verification_failed",
                                   "uart_overlay": uart.LEGACY_UART_OVERLAY, "desired_env_sha256": old_hash,
                                   "backup": "keep-old-backup"})
        legacy_file = "boot/overlay-user/" + uart.LEGACY_UART_OVERLAY + ".dtbo"
        self.put(legacy_file, "old-r1-overlay")
        state = self.prepare()
        self.assertEqual(state["status"], "pending_reboot")
        self.assertEqual((self.root / legacy_file).read_text(), "old-r1-overlay")
        self.assertIn("user_overlays=existing " + uart.UART_OVERLAY + "\n", self.env.read_text())
        prior = json.loads((Path(state["backup"]).parent / "previous-state.json").read_text())
        self.assertEqual(prior["backup"], "keep-old-backup")

    def test_missing_driver_clock_request_fails_even_if_actual_rate_is_48mhz(self):
        self.prepare()
        self.simulate_reboot()
        (self.root / "proc/device-tree/soc@3000000/uart@2500000/clock-frequency").unlink()
        self.assertFalse(uart.verify_runtime(self.root, self.system)["ready_for_servo"])

    def test_empty_pins_cannot_be_reported_ready(self):
        self.prepare()
        self.simulate_reboot()
        write_uart_hardware(self.root, pins=b"\0\0")
        result = uart.record_verification(self.root, self.system)
        self.assertEqual(result["status"], "verification_failed")
        self.assertFalse(result["verification"]["checks"]["uart_pin_groups_configured"])

    def test_24mhz_cannot_be_reported_ready(self):
        self.prepare()
        self.simulate_reboot()
        write_uart_hardware(self.root, rate=24000000)
        self.assertFalse(uart.verify_runtime(self.root, self.system)["checks"]["uart_clock_configured"])

    def test_missing_debugfs_and_wrong_owner_fail_closed(self):
        self.prepare()
        self.simulate_reboot()
        mux = self.root / "sys/kernel/debug/pinctrl/2000000.pinctrl/pinmux-pins"
        mux.write_text("pin 41 (PB9): device other.uart function uart0 group PB9\n")
        self.assertFalse(uart.verify_runtime(self.root, self.system)["ready_for_servo"])
        mux.unlink()
        self.assertFalse(uart.verify_runtime(self.root, self.system)["ready_for_servo"])

    def test_compile_failure_precedes_all_system_mutations(self):
        self.compiler.side_effect = ValueError("injected dtc failure")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "dtc failure"):
            self.prepare()
        self.assertEqual(before, self.snapshot())
        self.assertFalse(any(c[:3] == ("systemctl", "mask", "--now") for c in self.system.calls))

    def test_foreign_overlay_is_not_overwritten(self):
        self.put(uart.UART_ARTIFACT, "foreign artifact")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "different UART overlay"):
            self.prepare()
        self.assertEqual(before, self.snapshot())

    def test_pwm_overlay_is_preserved(self):
        self.env.write_text(fixture.ENV.replace("existing", "sun60i-a733-pwm0-pe3"))
        self.prepare()
        content = self.env.read_text()
        self.assertIn("user_overlays=sun60i-a733-pwm0-pe3 " + uart.UART_OVERLAY, content)
        self.assertEqual(content.count(uart.UART_OVERLAY), 1)
        self.prepare()
        self.assertEqual(self.env.read_text(), content)

    def test_old_verified_console_only_state_is_upgraded(self):
        # Simulate a v1 success whose checks did not include pinmux or clock.
        self.env.write_text(fixture.ENV + "console=display\nearlycon=off\n")
        uart.save_state(self.root, {"schema": "zelux.board-initialization/v1", "status": "verified",
                                   "verification": {"ready_for_servo": True}})
        state = self.prepare()
        self.assertEqual(state["status"], "pending_reboot")
        self.assertFalse(state["verification"]["ready_for_servo"])
        self.assertIn(uart.UART_OVERLAY, self.env.read_text())
        self.assertTrue((Path(state["backup"]).parent / "previous-state.json").is_file())

    def test_overlay_installed_before_boot_environment_change(self):
        real_apply = uart.apply_env
        def apply(path, original, rendered):
            self.assertEqual((self.root / uart.UART_ARTIFACT).read_bytes(), b"fixture-dtbo")
            return real_apply(path, original, rendered)
        with patch.object(uart, "apply_env", side_effect=apply):
            self.prepare()

    def test_inline_overlay_comment_preserved_and_duplicates_not_added(self):
        self.env.write_text(fixture.ENV.replace("existing\n", "existing # keep fan\n"))
        self.prepare()
        expected = "user_overlays=existing " + uart.UART_OVERLAY + " # keep fan\n"
        self.assertIn(expected, self.env.read_text())
        self.assertEqual(uart.plan(self.root)[3], [])

    def test_packaged_verifier_matches_standalone_generated_unit(self):
        unit = fixture.ROOT / "overlay/etc/systemd/system" / uart.VERIFY_UNIT
        self.assertEqual(unit.read_text("utf-8"), uart.SERVICE_TEXT)

    @unittest.skipUnless(os.name == "posix", "Linux locking")
    def test_workflow_lock_rejects_concurrent_initialization(self):
        with uart.workflow_lock(self.root):
            with self.assertRaisesRegex(ValueError, "another board initialization"):
                with uart.workflow_lock(self.root):
                    self.fail("concurrent workflow acquired lock")
