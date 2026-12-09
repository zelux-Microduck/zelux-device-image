import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay/usr/local/lib/zelux"
with patch.object(sys, "path", [str(LIB), *sys.path]):
    import hat_audio_deployment as hats


class HatDeploymentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "custom"
        self.state.mkdir()
        self.enterContext(patch.object(hats, "CONFIG", self.root / "device.toml"))
        self.enterContext(patch.object(hats, "STATUS", self.root / "status.json"))
        self.enterContext(patch.object(hats, "PROFILES", ROOT / "profiles"))
        for flag in ("O_NOFOLLOW", "O_NONBLOCK"):
            if not hasattr(os, flag):
                self.enterContext(patch.object(os, flag, 0, create=True))
        hats.CONFIG.write_text("[system]\nstate_dir = " + json.dumps(str(self.state)), encoding="utf-8")
        tree = self.root / "proc/device-tree"
        tree.mkdir(parents=True)
        (tree / "compatible").write_bytes(b"xunlong,orangepi-zero3w\0")
        self.board = hats.catalog.detect_board(hats.PROFILES / "boards", self.root)
        self.enterContext(patch.object(hats.catalog, "detect_board", return_value=self.board))
        self.data = {"schema": "zelux.hardware-topology/v1", "board_id": self.board["id"],
                     "board_fingerprint": self.board["fingerprint"], "bindings": [], "hats": [
                         {"id": "hat-1", "profile_id": "elec-rpi-robot-hat-d1",
                          "upstream": {"board_header": "main-40pin", "wiring": "standard"}}]}
        self.recipe = "orangepi-d1-aic3104"
        self.program, self.offline = self.root / "installer.py", self.root / "offline"
        self.enterContext(patch.dict(hats.RECIPES, {self.recipe: (self.program, self.offline)}))
        self.deploy = Mock()
        self.load = self.enterContext(patch.object(hats.runpy, "run_path", return_value={"prepare_applied": self.deploy}))

    def save(self):
        (self.state / "hardware-topology.json").write_text(json.dumps(self.data))

    def test_only_current_applied_standard_d1_is_privileged(self):
        (self.state / "hardware-draft.json").write_text(json.dumps(self.data))
        hats.reconcile()
        self.deploy.assert_not_called()
        self.data["board_fingerprint"] = "different-board"
        self.save()
        with self.assertRaises(ValueError):
            hats.reconcile()
        self.deploy.assert_not_called()
        self.data["board_fingerprint"] = self.board["fingerprint"]
        self.data["hats"][0]["upstream"]["wiring"] = "custom"
        self.save()
        with self.assertRaises(ValueError):
            hats.reconcile()
        self.deploy.assert_not_called()

    def test_offline_reconciliation_status_failure_and_retry(self):
        self.save()
        self.offline.touch()
        def pending(guard, offline):
            self.assertTrue(offline)
            self.assertEqual(json.loads(hats.STATUS.read_bytes())["state"], "preparing")
            guard()
            return True
        self.deploy.side_effect = pending
        hats.reconcile()
        self.assertEqual(json.loads(hats.STATUS.read_bytes())["state"], "reboot_required")
        self.load.assert_called_once_with(str(self.program))
        self.deploy.side_effect = OSError("missing headers")
        with self.assertRaises(OSError):
            hats.reconcile()
        status = json.loads(hats.STATUS.read_bytes())
        self.assertEqual((status["state"], status["board_fingerprint"]), ("error", self.board["fingerprint"]))
        route = hats.selected_route()
        self.assertEqual(status["route_fingerprint"], route["route_fingerprint"])
        self.assertEqual(status["driver_id"], route["driver_id"])
        self.assertEqual(status["deployment_id"], self.recipe)
        self.assertIn("missing headers", status["detail"])
        self.deploy.side_effect = None
        self.deploy.return_value = False
        hats.reconcile()
        self.assertEqual(json.loads(hats.STATUS.read_bytes())["state"], "ready")

    def test_removing_mounted_hat_during_preparation_clears_state(self):
        self.save()
        def removed(guard, offline):
            self.data["hats"].clear()
            self.save()
            guard()
            self.fail("Removed HAT passed install guard")
        self.deploy.side_effect = removed
        hats.reconcile()
        self.assertFalse(hats.STATUS.exists())

    def test_recipe_id_from_catalog_cannot_supply_an_executable(self):
        self.save()
        route = {**hats.selected_route(), "deployment_id": "/tmp/untrusted.py"}
        with patch.object(hats, "selected_route", return_value=route), self.assertRaises(ValueError):
            hats.reconcile()
        self.load.assert_not_called()
        self.assertEqual(json.loads(hats.STATUS.read_bytes())["state"], "error")

    def test_runtime_only_route_clears_previous_deployment(self):
        self.save()
        route = dict(hats.selected_route(), deployment_id=None)
        hats.STATUS.write_text('{"state":"reboot_required"}')
        with patch.object(hats, "selected_route", return_value=route):
            hats.reconcile()
        self.load.assert_not_called()
        self.assertFalse(hats.STATUS.exists())

    def test_failure_after_switching_routes_reconciles_the_current_route(self):
        self.save()
        route = hats.selected_route()
        self.assertIsNotNone(route)
        replacement = dict(route, route_fingerprint="replacement")
        with patch.object(hats, "selected_route", return_value=route) as current:
            def install(guard, offline):
                if self.deploy.call_count == 1:
                    current.return_value = replacement
                    raise OSError("old codec disappeared")
                guard()
                return False
            self.deploy.side_effect = install
            hats.reconcile()
        self.assertEqual(self.deploy.call_count, 2)
        status = json.loads(hats.STATUS.read_bytes())
        self.assertEqual((status["state"], status["route_fingerprint"]), ("ready", "replacement"))

    def test_unrelated_stale_fan_binding_does_not_block_speaker(self):
        self.data["bindings"] = [{"device_id": "fan-1", "hat_id": "hat-1", "connector": "old-fan-port",
                                  "usage": "fan-pwm-with-optional-tach", "tach": False}]
        self.save()
        self.deploy.return_value = False
        hats.reconcile()
        self.assertEqual(json.loads(hats.STATUS.read_bytes())["state"], "ready")
