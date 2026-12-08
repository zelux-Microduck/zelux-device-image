import json
from pathlib import Path
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[1]


class BoardProtocolTests(unittest.TestCase):
    def test_setup_pin_catalogue_is_accepted_by_wire_contract(self):
        path = ROOT.parent / "zelux-protocol/schemas/fan-pwm-setup.schema.json"
        if not path.exists():
            self.skipTest("sibling protocol repository required")
        import jsonschema
        wire = jsonschema.Draft202012Validator(json.loads(path.read_text("utf-8")))
        runtime = runpy.run_path(str(ROOT.parent / "zelux-fan/pwm_runtime.py"))
        for profile, pins in ((runtime["PROFILE"], runtime["PIN_OVERLAYS"]),
                              (runtime["ORANGE_PROFILE"], runtime["ORANGE_PINS"])):
            for identifier, (number, function, *_) in pins.items():
                wire.validate({"module": "fan", "op": "pwm_setup_preview", "pin_id": identifier})
                mapped = {"id": identifier, "pin": number, "function": function, "label": function,
                          "configured": False, "ready": False, "state": "overlay_required", "reason": "",
                          "pinctrl_active": False, "overlay_available": True}
                wire.validate({"ok": True, "pwm_setup": {"profile": profile, "mapped_pins": [mapped],
                               "board": profile, "kernel": "", "state": "overlay_required", "reason": "",
                               "overlay_supported": True, "reboot_required": False}})


if __name__ == "__main__":
    unittest.main()
