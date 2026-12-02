import ast
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class BoardProtocolTests(unittest.TestCase):
    def test_setup_pin_catalogue_is_accepted_by_wire_contract(self):
        path = ROOT.parent / "zelux-protocol/schemas/fan-pwm-setup.schema.json"
        if not path.exists():
            self.skipTest("sibling protocol repository required")
        schema = json.loads(path.read_text("utf-8"))["$defs"]
        tree = ast.parse((ROOT / "overlay/usr/local/sbin/zelux-pwm-setupd").read_text("utf-8"))
        pins = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in ("PIN_OVERLAYS", "ORANGE_PINS") for t in node.targets):
                pins.update(ast.literal_eval(node.value))
        self.assertEqual(set(pins), set(schema["request"]["properties"]["pin_id"]["enum"]))
        self.assertEqual(set(pins), set(schema["pin"]["properties"]["id"]["enum"]))
        for row in pins.values():
            self.assertIn(row[1], schema["pin"]["properties"]["function"]["enum"])


if __name__ == "__main__":
    unittest.main()
