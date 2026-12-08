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
        self.enterContext(patch.object(hats, "OFFLINE", self.root / "offline"))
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
        self.deploy = Mock()

    def save(self):
        (self.state / "hardware-topology.json").write_text(json.dumps(self.data))

    def reconcile(self):
        hats.reconcile(self.deploy, Path.write_bytes)

    def test_only_current_applied_standard_d1_is_privileged(self):
        (self.state / "hardware-draft.json").write_text(json.dumps(self.data))
        self.reconcile()
        self.deploy.assert_not_called()
        self.data["board_fingerprint"] = "different-board"
        self.save()
        self.reconcile()
        self.deploy.assert_not_called()
        self.data["board_fingerprint"] = self.board["fingerprint"]
        self.data["hats"][0]["upstream"]["wiring"] = "custom"
        self.save()
        with self.assertRaises(ValueError):
            self.reconcile()
        self.deploy.assert_not_called()

    def test_offline_reconciliation_status_failure_and_retry(self):
        self.save()
        hats.OFFLINE.touch()
        def pending(guard, offline):
            self.assertTrue(offline)
            self.assertEqual(json.loads(hats.STATUS.read_bytes())["state"], "preparing")
            guard()
            return True
        self.deploy.side_effect = pending
        self.reconcile()
        self.assertEqual(json.loads(hats.STATUS.read_bytes())["state"], "reboot_required")
        self.deploy.side_effect = OSError("missing headers")
        with self.assertRaises(OSError):
            self.reconcile()
        status = json.loads(hats.STATUS.read_bytes())
        self.assertEqual((status["state"], status["board_fingerprint"]), ("error", self.board["fingerprint"]))
        self.assertIn("missing headers", status["detail"])
        self.deploy.side_effect = None
        self.deploy.return_value = False
        self.reconcile()
        self.assertEqual(json.loads(hats.STATUS.read_bytes())["state"], "ready")

    def test_removing_mounted_hat_during_preparation_clears_state(self):
        self.save()
        def removed(guard, offline):
            self.data["hats"].clear()
            self.save()
            guard()
            self.fail("Removed HAT passed install guard")
        self.deploy.side_effect = removed
        self.reconcile()
        self.assertFalse(hats.STATUS.exists())
