import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hardware_catalog_test", ROOT / "overlay/usr/local/lib/zelux/hardware_catalog.py")
catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(catalog)


def topology(tach=False, connector="J7"):
    return {"schema": "zelux.hardware-topology/v1", "hats": [{"id": "hat-1", "profile_id": "elec-rpi-robot-hat-d1",
        "upstream": {"board_header": "main-40pin", "wiring": "standard"}}],
        "bindings": [{"device_id": "fan-1", "hat_id": "hat-1", "connector": connector,
        "usage": "fan-pwm-with-optional-tach", "tach": tach}]}


class HardwareCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tree = self.root / "proc/device-tree"
        self.tree.mkdir(parents=True)
        self.profiles = ROOT / "profiles/boards"

    def detect(self, compatible=b"xunlong,orangepi-zero3w\0arm,sun60iw2p1\0"):
        (self.tree / "compatible").write_bytes(compatible)
        return catalog.detect_board(self.profiles, self.root)

    def test_identity_states_and_manual_is_not_manual_selection(self):
        self.assertEqual(catalog.detect_board(self.profiles, self.root)["state"], "identity_unavailable")
        detected = self.detect()
        self.assertEqual((detected["id"], detected["state"], detected["status"]),
                         ("orangepi-zero3w", "acceptance_pending", "manual"))
        self.assertEqual(self.detect(b"arm,sun60iw2p1\0")["state"], "unknown_board")
        self.assertEqual(self.detect(b"radxa,zero-3w\0xunlong,orangepi-zero3w\0")["state"], "ambiguous_identity")
        (self.tree / "model").write_bytes(b"Radxa ZERO 3E\0")
        self.assertEqual(self.detect(b"radxa,zero3\0")["state"], "unknown_board")
        (self.tree / "model").write_bytes(b"An unrelated board\0")
        self.assertEqual(self.detect()["state"], "identity_mismatch")
        self.assertEqual(self.detect(b"radxa,zero3\0xunlong,orangepi-zero3w\0")["state"], "ambiguous_identity")

    def test_selected_file_cannot_override_identity(self):
        selected = self.root / "etc/zelux/board.json"
        selected.parent.mkdir(parents=True)
        selected.write_text('{"id":"radxa-zero3w"}')
        self.assertEqual(self.detect()["state"], "identity_mismatch")
        with self.assertRaises(ValueError):
            catalog.require_board(self.detect())
        self.assertEqual(catalog.detect_board(self.profiles, self.root, check_selection=False)["id"], "orangepi-zero3w")

    def test_additional_pins_preserve_saved_board_identity_without_overriding_wiring(self):
        current = self.detect()
        previous = json.loads((self.profiles / "orangepi-zero3w.json").read_text("utf-8"))
        added = previous.pop("additional_headers")
        directory = self.root / "boards"
        directory.mkdir()
        path = directory / "orangepi-zero3w.json"
        path.write_text(json.dumps(previous))
        old_board = catalog.detect_board(directory, self.root)
        self.assertEqual(current["fingerprint"], old_board["fingerprint"])
        self.assertEqual(current["profile"]["headers"]["main-40pin"]["7"], added["main-40pin"]["7"])
        added["main-40pin"]["21"] = added["main-40pin"]["7"]
        path.write_text(json.dumps({**previous, "additional_headers": added}))
        self.assertEqual(catalog.detect_board(directory, self.root)["state"], "identity_unavailable")
        previous["headers"]["main-40pin"]["21"]["soc_pin"] = "PB4"
        path.write_text(json.dumps(previous))
        self.assertNotEqual(current["fingerprint"], catalog.detect_board(directory, self.root)["fingerprint"])

    def test_speaker_driver_requires_a_supported_board_and_hat(self):
        profile, = catalog.hat_catalog(ROOT / "profiles/hats")
        board = self.detect()
        self.assertEqual(catalog.speaker_driver_id(board, profile), "zelux.speaker.aic3104")
        for unsupported in (None, {**profile, "speaker": {}}, {**profile, "id": "another-hat"}):
            self.assertIsNone(catalog.speaker_driver_id(board, unsupported))
        self.assertIsNone(catalog.speaker_driver_id({**board, "state": "identity_mismatch"}, profile))
        self.assertIsNone(catalog.speaker_driver_id(self.detect(b"radxa,zero3\0"), profile))

    def test_applied_speaker_preserves_legacy_status_and_ignores_fan_and_name_edits(self):
        board = self.detect()
        profile, = catalog.hat_catalog(ROOT / "profiles/hats")
        stored = dict(topology(), board_id=board["id"], board_fingerprint=board["fingerprint"])
        route = catalog.resolve_applied_speaker(board, [profile], stored)
        self.assertEqual((route["driver_id"], route["deployment_id"], route["accepts_legacy_status"]),
                         ("zelux.speaker.aic3104", "orangepi-d1-aic3104", True))
        stored["hats"][0]["name"] = "Robot"
        stored["bindings"][0]["connector"] = "removed-fan-port"
        self.assertEqual(catalog.resolve_applied_speaker(board, [{**profile, "version": 3}], stored), route)
        without_speaker = {k: v for k, v in profile.items() if k != "speaker"}
        self.assertIsNone(catalog.resolve_applied_speaker(board, [without_speaker], stored))
        self.assertIsNone(catalog.resolve_applied_speaker(board, [profile], {**stored, "hats": []}))

    def test_applied_speaker_checks_mount_board_fingerprint_and_physical_wiring(self):
        board = self.detect()
        profile, = catalog.hat_catalog(ROOT / "profiles/hats")
        stored = dict(topology(), board_id=board["id"], board_fingerprint=board["fingerprint"])
        for key in ("board_id", "board_fingerprint", "schema", "hats"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                catalog.resolve_applied_speaker(board, [profile], {**stored, key: "changed"})
        changed = copy.deepcopy(profile)
        changed["speaker"]["i2s"]["host_out"] = 38
        with self.assertRaisesRegex(ValueError, "接线"):
            catalog.resolve_applied_speaker(board, [changed], stored)
        stored["hats"][0]["upstream"]["wiring"] = "custom"
        with self.assertRaisesRegex(ValueError, "标准排针"):
            catalog.resolve_applied_speaker(board, [profile], stored)

    def test_second_speaker_uses_only_the_installed_route_and_invalidates_changed_receipts(self):
        board = {**self.detect(), "id": "fixture-board"}
        profile = {"id": "other-hat", "speaker": {"codec": "fixture", "output": "line"}}
        stored = dict(topology(), board_id=board["id"], board_fingerprint=board["fingerprint"])
        stored["hats"][0]["profile_id"] = profile["id"]
        # User-editable state cannot select a driver or privileged deployment.
        stored.update(driver_id="zelux.speaker.other", deployment_id="untrusted")
        entry = {"driver_id": "zelux.speaker.fixture", "deployment_id": None,
                 "speaker_sha256": catalog.fingerprint(profile["speaker"])}
        routes_file = self.root / "speaker-routes.json"
        def save():
            routes_file.write_text(json.dumps({board["id"]: {profile["id"]: entry}}), encoding="utf-8")
        save()
        with patch.object(catalog, "SPEAKER_ROUTES", routes_file):
            route = catalog.resolve_applied_speaker(board, [profile], stored)
            self.assertEqual((route["driver_id"], route["deployment_id"], route["accepts_legacy_status"]),
                             ("zelux.speaker.fixture", None, False))
            self.assertIsNone(catalog.speaker_driver_id(board, profile))
            entry["driver_id"] = catalog.D1_AIC3104_DRIVER
            save()
            self.assertIsNone(catalog.speaker_driver_id(board, profile))
            entry["deployment_id"] = "fixture-setup"
            save()
            self.assertNotEqual(catalog.resolve_applied_speaker(board, [profile], stored)["route_fingerprint"],
                                route["route_fingerprint"])
            entry["deployment_id"] = "/usr/bin/some-tool"
            save()
            with self.assertRaisesRegex(ValueError, "部署标识无效"):
                catalog.resolve_applied_speaker(board, [profile], stored)
            routes_file.unlink()
            with self.assertRaisesRegex(ValueError, "无法读取"):
                catalog.resolve_applied_speaker(board, [profile], stored)

    def test_d1_routes_are_board_specific_and_contain_no_linux_numbers(self):
        hats = catalog.hat_catalog(ROOT / "profiles/hats")
        self.assertEqual([h["model"] for h in hats], ["D1"])
        orange = catalog.resolve_topology(self.detect(), hats, topology(True))[0]
        radxa = catalog.resolve_topology(self.detect(b"radxa,zero-3w\0"), hats, topology(True))[0]
        self.assertEqual(orange["pwm_pin_id"], "orangepi-zero3w-pin21-pwm0-pe3")
        self.assertEqual(orange["tach_mapping"]["gpio_offset"], 128)
        self.assertEqual(radxa["pwm_pin_id"], "radxa-zero3w-pin21-pwm12-m1")
        self.assertEqual(orange["signals"]["supply"]["volts"], 3.3)
        text = json.dumps(hats)
        self.assertNotIn("pwmchip", text)
        self.assertNotIn("GPIO150", text)

    def test_orangepi_d1_fan_choices_match_mapped_connectors(self):
        board = self.detect()
        hats = catalog.hat_catalog(ROOT / "profiles/hats")
        choices = hats[0]["fan_ports_by_board"][board["id"]]
        self.assertEqual(set(choices), {"J6", "J7"})
        for port in choices:
            route, = catalog.resolve_topology(board, hats, topology(True, port))
            self.assertEqual(route["connector"], port)
        self.assertIn("对调", choices["J6"])
        self.assertIn("MCLK0", choices["J7"])

    def test_j6_uses_swapped_pwm_and_fg_and_requires_host_mapping(self):
        hats = catalog.hat_catalog(ROOT / "profiles/hats")
        route, = catalog.resolve_topology(self.detect(), hats, topology(True, "J6"))
        self.assertEqual(route["pwm_pin_id"], "orangepi-zero3w-pin7-pwm0-pb4")
        self.assertEqual(route["signals"]["pwm"], {"connector_pin": 3, "header_pin": 7})
        self.assertEqual(route["signals"]["tach"], {"connector_pin": 4, "header_pin": 29})
        self.assertEqual(route["tach_mapping"]["soc_pin"], "PE12")
        self.assertEqual(route["tach_mapping"]["gpio_offset"], 140)
        without_fg, = catalog.resolve_topology(self.detect(), hats, topology(False, "J6"))
        self.assertIsNone(without_fg["tach_mapping"])
        with self.assertRaisesRegex(ValueError, "主控档案尚无 J6"):
            catalog.resolve_topology(self.detect(b"radxa,zero-3w\0"), hats, topology(False, "J6"))

    def test_j6_and_j7_cannot_bind_different_fans_to_one_pwm_channel(self):
        hats = catalog.hat_catalog(ROOT / "profiles/hats")
        config = topology(True, "J6")
        config["bindings"].append({**config["bindings"][0], "connector": "J7", "device_id": "fan-2"})
        with self.assertRaisesRegex(ValueError, "J6 和 J7 共用 PWM 通道"):
            catalog.resolve_topology(self.detect(), hats, config)

    def test_unknown_c1_duplicate_interface_spoofed_board_and_custom_wiring_rejected(self):
        hats, detected = catalog.hat_catalog(ROOT / "profiles/hats"), self.detect()
        cases = []
        bad = topology(); bad["board_id"] = "radxa-zero3w"; cases.append(bad)
        bad = topology(); bad["hats"][0]["profile_id"] = "elec-rpi-robot-hat-c1"; cases.append(bad)
        bad = topology(); bad["bindings"].append(copy.deepcopy(bad["bindings"][0])); cases.append(bad)
        bad = topology(); bad["hats"][0]["upstream"]["wiring"] = "custom"; cases.append(bad)
        for bad in cases:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                catalog.resolve_topology(detected, hats, bad)

    def test_all_d1_connectors_follow_schematic_not_raspberry_gpio_numbers(self):
        profile = catalog.hat_catalog(ROOT / "profiles/hats")[0]
        self.assertEqual(set(profile["connectors"]), {"J5", "J6", "J7", "J8"})
        expected = {"J5": ("sda", 3, "scl", 5), "J6": ("io1", 7, "io2", 29),
                    "J7": ("tach", 24, "pwm", 21), "J8": ("io1", 19, "io2", 23)}
        for key, (first, pin3, second, pin4) in expected.items():
            with self.subTest(connector=key):
                signals = profile["connectors"][key]["signals"]
                self.assertEqual(signals["ground"], {"connector_pin": 1})
                self.assertEqual(signals["supply"], {"connector_pin": 2, "volts": 3.3})
                self.assertEqual(signals[first], {"connector_pin": 3, "header_pin": pin3})
                self.assertEqual(signals[second], {"connector_pin": 4, "header_pin": pin4})
        self.assertIn("R16/R17", profile["connectors"]["J6"]["electrical"])

    def test_non_pwm_ports_reject_fan_and_generic_gpio_devices_require_an_executor(self):
        hats, detected = catalog.hat_catalog(ROOT / "profiles/hats"), self.detect()
        for key in ("J5", "J8"):
            with self.subTest(connector=key):
                with self.assertRaisesRegex(ValueError, key + " 不支持"):
                    catalog.resolve_topology(detected, hats, topology(connector=key))
        for key, usage in (("J5", "i2c"), ("J6", "gpio-pair"), ("J8", "gpio-pair")):
            with self.subTest(connector=key, usage=usage):
                bad = topology(connector=key)
                bad["bindings"][0]["usage"] = usage
                with self.assertRaisesRegex(ValueError, "执行器尚未实现"):
                    catalog.resolve_topology(detected, hats, bad)

    def test_connector_schema_rejects_wrong_pin_supply_and_resource_numbers(self):
        import jsonschema
        schema = json.loads((ROOT.parent / "zelux-protocol/schemas/hat-profile.schema.json").read_text("utf-8"))
        profile = catalog.hat_catalog(ROOT / "profiles/hats")[0]
        legacy = copy.deepcopy(profile)
        legacy["version"] = 1
        legacy.pop("speaker")
        legacy.pop("fan_ports_by_board")
        legacy["connectors"] = {"J7": legacy["connectors"]["J7"]}
        jsonschema.validate(legacy, schema)
        legacy["version"] = 2
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(legacy, schema)
        legacy["connectors"] = copy.deepcopy(profile["connectors"])
        legacy["connectors"]["J6"]["usage"] = ["gpio-pair"]
        legacy["connectors"]["J6"].pop("fan_signals")
        jsonschema.validate(legacy, schema)
        bad_roles = copy.deepcopy(profile)
        bad_roles["connectors"]["J6"]["fan_signals"] = {"pwm": "io2", "tach": "io1"}
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(bad_roles, schema)
        bad_audio = copy.deepcopy(profile)
        bad_audio["speaker"]["i2s"]["host_out"] = 38
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(bad_audio, schema)
        for key in ("J5", "J6", "J7", "J8"):
            for mutation in ("supply", "pin", "linux"):
                with self.subTest(connector=key, mutation=mutation):
                    bad = copy.deepcopy(profile)
                    port = bad["connectors"][key]
                    if mutation == "supply":
                        port["signals"]["supply"]["volts"] = 5
                    elif mutation == "pin":
                        next(s for s in port["signals"].values() if "header_pin" in s)["header_pin"] = 40
                    else:
                        port["pwmchip"] = 0
                    with self.assertRaises(jsonschema.ValidationError):
                        jsonschema.validate(bad, schema)

    def test_client_schema_matches_resolver(self):
        import jsonschema
        schema = json.loads((ROOT.parent / "zelux-protocol/schemas/hardware-topology.schema.json").read_text("utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.validate(topology(), schema)
        hat_schema = json.loads((ROOT.parent / "zelux-protocol/schemas/hat-profile.schema.json").read_text("utf-8"))
        jsonschema.Draft202012Validator.check_schema(hat_schema)
        for profile in catalog.hat_catalog(ROOT / "profiles/hats"):
            jsonschema.validate(profile, hat_schema)
        bad = topology(); bad["board_id"] = "orangepi-zero3w"
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(bad, schema)
        api = json.loads((ROOT.parent / "zelux-protocol/schemas/hardware-api.schema.json").read_text("utf-8"))
        try:
            from referencing import Registry, Resource
        except ImportError:
            # Older distro jsonschema still supports Draft202012; resolve locally, never fetch URLs.
            resolver = jsonschema.RefResolver.from_schema(api, store={schema["$id"]: schema})
            validator = jsonschema.Draft202012Validator(api, resolver=resolver)
        else:
            registry = Registry().with_resource(schema["$id"], Resource.from_contents(schema))
            validator = jsonschema.Draft202012Validator(api, registry=registry)
        validator.validate({"module": "hardware", "op": "preview", "request": {"topology": topology()}})
        with self.assertRaises(jsonschema.ValidationError):
            validator.validate({"module": "hardware", "op": "preview", "request": {"topology": bad}})

    def test_runtime_route_uses_physical_tach_header_and_requires_unique_pwm(self):
        hats = catalog.hat_catalog(ROOT / "profiles/hats")
        route, = catalog.resolve_topology(self.detect(b"radxa,zero-3w\0"), hats, topology(True))
        chip = self.root / "sys/class/gpio/gpiochip200"
        chip.mkdir(parents=True)
        for field, value in (("label", "gpio4"), ("base", "200"), ("ngpio", "32")):
            (chip / field).write_text(value)
        pin = {"id": route["pwm_pin_id"], "pin": 21, "ready": True, "chip": 3, "channel": 0}
        tach = {"id": "board-alternate-output", "pin": 24, "ready": False}
        runtime = catalog.runtime_route(route, [pin, tach], self.root)
        self.assertEqual(runtime["pwm"], {"chip": 3, "channel": 0})
        self.assertEqual(runtime["tach_gpio"], 222)
        self.assertEqual(runtime["tach_pwm_pin_ids"], ["board-alternate-output"])
        for invalid in ([pin, pin], [{**pin, "chip": None}], [{**pin, "channel": False}]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                catalog.runtime_route(route, invalid, self.root)

    def test_j6_runtime_resolves_pe12_from_the_gpiochip_and_rejects_j7_pin(self):
        route, = catalog.resolve_topology(self.detect(), catalog.hat_catalog(ROOT / "profiles/hats"), topology(True, "J6"))
        chip = self.root / "sys/class/gpio/gpiochip512"
        chip.mkdir(parents=True)
        for field, value in (("label", "2000000.pinctrl"), ("base", "512"), ("ngpio", "352")):
            (chip / field).write_text(value)
        j6 = {"id": route["pwm_pin_id"], "pin": 7, "ready": True, "chip": 0, "channel": 0}
        runtime = catalog.runtime_route(route, [j6], self.root)
        self.assertEqual(runtime["tach_gpio"], 512 + 140)
        with self.assertRaisesRegex(ValueError, "J6 PWM 尚未就绪"):
            catalog.runtime_route(route, [{**j6, "id": "orangepi-zero3w-pin21-pwm0-pe3", "pin": 21}], self.root)

    def test_installer_live_detection_cannot_be_overridden(self):
        spec = importlib.util.spec_from_file_location("board_install_test", ROOT / "overlay/usr/local/lib/zelux/board_profile.py")
        board = importlib.util.module_from_spec(spec); spec.loader.exec_module(board)
        self.detect()
        (self.root / "proc/cmdline").write_text("console=tty1")
        self.assertEqual(board.resolve(self.profiles, self.root, check_identity=True)["id"], "orangepi-zero3w")
        with self.assertRaisesRegex(ValueError, "assertion"):
            board.resolve(self.profiles, self.root, "radxa-zero3w", check_identity=True)
        self.detect(b"unknown,board\0")
        with self.assertRaises(ValueError):
            board.resolve(self.profiles, self.root, "generic-linux", servo_port="/dev/ttyUSB0", check_identity=True)

    def test_fg_enabled_pinctrl_conflict_is_rejected_without_export(self):
        group = self.tree / "pinctrl/spi-pins"
        group.mkdir(parents=True)
        (group / "pins").write_bytes(b"PE0\0")
        (group / "phandle").write_bytes(b"\0\0\0\x01")
        consumer = self.tree / "spi"
        consumer.mkdir()
        (consumer / "pinctrl-0").write_bytes(b"\0\0\0\x01")
        with self.assertRaisesRegex(ValueError, "占用"):
            catalog.assert_gpio_mux_free({"soc_pin": "PE0"}, self.root)
        (consumer / "status").write_bytes(b"disabled\0")
        catalog.assert_gpio_mux_free({"soc_pin": "PE0"}, self.root)
