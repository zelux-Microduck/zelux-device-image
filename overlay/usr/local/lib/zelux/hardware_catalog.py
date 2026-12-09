"""Read-only Board/HAT identity and wiring resolver. No hardware writes or probing."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False).encode()).hexdigest()


def detect_board(profiles, root=Path("/"), *, check_selection=True):
    root = Path(root)
    result = {"state": "identity_unavailable", "id": None, "name": "未识别主控",
              "status": "unknown", "compatible": [], "model": "", "profile": None}
    try:
        tree = root / "proc/device-tree"
        if not (tree / "compatible").is_file():
            tree = root / "sys/firmware/devicetree/base"
        ids = (tree / "compatible").read_bytes().decode("utf-8").strip("\0").split("\0")
        model = (tree / "model").read_bytes().decode("utf-8").strip("\0") if (tree / "model").exists() else ""
        result.update(compatible=ids, model=model)
        matches, raw_matches = [], []
        additional_headers = {}
        paths = sorted(Path(profiles).glob("*.json"))
        if not paths:
            raise ValueError("board catalog is not installed")
        for path in paths:
            data = json.loads(path.read_text("utf-8"))
            if data.get("schema") != "zelux.board-profile/v1":
                raise ValueError("invalid board catalog schema")
            if set(ids) & set(data.get("compatible", [])):
                raw_matches.append(data)
                # The shared zero3 compatible also appears on the Ethernet variant.
                if data["id"] == "radxa-zero3w" and any(
                        "zero3e" in re.sub(r"[^a-z0-9]", "", value.lower()) for value in [model, *ids]):
                    continue
                matches.append(data)
        if len(raw_matches) > 1:
            result.update(state="ambiguous_identity", reason="主控身份匹配多个档案")
        elif matches and model and matches[0].get("models") and model.casefold() not in {s.casefold() for s in matches[0]["models"]}:
            result.update(state="identity_mismatch", reason="设备树 model 与 compatible 对应型号不一致")
        elif not matches:
            result.update(state="unknown_board", reason="未知主控；请补充板卡档案，不允许手选其他型号")
        else:
            data = matches[0]
            # Additional connector mappings must not invalidate a saved board identity
            # or its speaker status. A change to existing wiring needs a new profile revision.
            additional_headers = data.pop("additional_headers", {})
            for name, pins in additional_headers.items():
                if name not in data.get("headers", {}) or pins.keys() & data["headers"][name].keys():
                    raise ValueError("additional header pins must extend an existing header without overrides")
            result.update(id=data["id"], name=data["name"], status=data["status"], profile=data,
                          state="recognized" if data["status"] == "supported" else "acceptance_pending",
                          reason="" if data["status"] == "supported" else "已识别主控，实机验收尚未完成")
            selection = root / "etc/zelux/board.json"
            if check_selection and selection.exists():
                saved = json.loads(selection.read_text("utf-8"))
                if saved.get("id") != data["id"]:
                    result.update(state="identity_mismatch", reason="实际主控与既有板卡配置不一致，需显式迁移")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        result.update(state="identity_unavailable", reason="无法验证主控身份：" + str(exc))
    result["fingerprint"] = fingerprint(result)
    if result["profile"]:
        for name, pins in additional_headers.items():
            result["profile"]["headers"][name].update(pins)
    return result


def require_board(board):
    if board.get("state") not in ("recognized", "acceptance_pending") or board.get("status") == "pending":
        raise ValueError(board.get("reason") or "主控尚未适配")


def hat_catalog(directory):
    profiles = []
    for path in sorted(Path(directory).glob("*.json")):
        data = json.loads(path.read_text("utf-8"))
        if data.get("schema") == "zelux.hat-profile/v1":
            if any(p["id"] == data["id"] for p in profiles):
                raise ValueError("duplicate HAT profile id")
            profiles.append(data)
    return profiles


SPEAKER_ROUTES = Path(__file__).with_name("speaker-routes.json")
# Published name used by earlier versions of the root deployment helper.
D1_AIC3104_DRIVER = "zelux.speaker.aic3104"


def _speaker_route(board, profile):
    if (board.get("state") not in ("recognized", "acceptance_pending") or board.get("status") == "pending"
            or not profile or not isinstance(profile.get("speaker"), dict)):
        return None
    try:
        routes = json.loads(SPEAKER_ROUTES.read_text("utf-8"))
        entry = routes.get(board["id"], {}).get(profile["id"])
        if entry is None or entry["speaker_sha256"] != fingerprint(profile["speaker"]):
            return None
        driver_id, deployment_id = entry["driver_id"], entry["deployment_id"]
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        raise ValueError("无法读取已安装的扬声器适配档案：" + str(exc)) from exc
    if (not isinstance(driver_id, str) or not re.fullmatch(r"zelux\.speaker\.[a-z0-9][a-z0-9_.-]*", driver_id)
            or (deployment_id is not None and
                (not isinstance(deployment_id, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", deployment_id)))):
        raise ValueError("扬声器适配档案的驱动或部署标识无效")
    signature = fingerprint({"board_id": board["id"], "hat_profile_id": profile["id"],
                             "driver_id": driver_id, "deployment_id": deployment_id, "speaker": profile["speaker"]})
    return {"driver_id": driver_id, "deployment_id": deployment_id,
            "route_fingerprint": signature, "accepts_legacy_status": signature == entry.get("legacy_status_fingerprint")}


def speaker_driver_id(board, profile):
    """Older callers dispatch the original installer using only the driver ID."""
    route = _speaker_route(board, profile)
    return route["driver_id"] if route and route["accepts_legacy_status"] else None


def resolve_applied_speaker(board, profiles, stored):
    """Resolve the applied HAT's onboard speaker independently of any connected fans."""
    if not isinstance(stored, dict) or stored.get("schema") != "zelux.hardware-topology/v1":
        raise ValueError("已保存的硬件拓扑格式无效")
    mounts = _mounted_profiles(profiles, stored.get("hats"))
    if not mounts:
        return None
    require_board(board)
    if stored.get("board_id") != board["id"] or stored.get("board_fingerprint") != board["fingerprint"]:
        raise ValueError("主控身份或档案已变化，请重新应用 HAT 拓扑")
    profile = next(iter(mounts.values()))
    if "speaker" not in profile:
        return None
    route = _speaker_route(board, profile)
    if route is None:
        raise ValueError("当前主控与 HAT 的扬声器接线尚无适配方案")
    return {**route, "board_fingerprint": board["fingerprint"]}


def runtime_route(route, pins, root=Path("/")):
    matches = [p for p in pins if p.get("id") == route["pwm_pin_id"]]
    if len(matches) != 1 or matches[0].get("ready") is not True:
        raise ValueError(f"{route['connector']} PWM 尚未就绪；先预览设备树配置，重启后重新验证")
    pin = matches[0]
    if any(type(pin.get(k)) is not int or not 0 <= pin[k] <= 255 for k in ("chip", "channel")):
        raise ValueError(f"{route['connector']} PWM 控制器或通道无效")
    gpio = None
    tach_pin_ids = []
    if route["tach"]:
        tach = route["tach_mapping"]
        assert_gpio_mux_free(tach, root)
        tach_header = route["signals"]["tach"]["header_pin"]
        tach_pin_ids = [p["id"] for p in pins if p.get("pin") == tach_header]
        matches = []
        for chip in (Path(root) / "sys/class/gpio").glob("gpiochip*"):
            try:
                base = int((chip / "base").read_text())
                if (base >= 0 and (chip / "label").read_text().strip() == tach["gpio_chip_label"]
                        and 0 <= tach["gpio_offset"] < int((chip / "ngpio").read_text())):
                    matches.append(base + tach["gpio_offset"])
            except (OSError, ValueError):
                continue
        if len(matches) != 1:
            raise ValueError(f"{route['connector']} FG GPIO 控制器尚未唯一核实，可先不配置测速")
        gpio = matches[0]
    return {"pwm": {"chip": pin["chip"], "channel": pin["channel"]},
            "pwm_pin": pin["id"], "tach_gpio": gpio, "tach_pwm_pin_ids": tach_pin_ids}


def assert_gpio_mux_free(mapping, root):
    """Reject enabled DT pinctrl consumers of optional FG, without requesting GPIO."""
    root = Path(root)
    tree = root / "proc/device-tree"
    if not tree.exists():
        tree = root / "sys/firmware/devicetree/base"
    groups = set()
    for prop in tree.rglob("*"):
        relevant = False
        if prop.name in ("pins", "allwinner,pins") and mapping.get("soc_pin"):
            relevant = mapping["soc_pin"].encode() in prop.read_bytes().split(b"\0")
        elif prop.name == "rockchip,pins" and "gpio_bank" in mapping:
            raw = prop.read_bytes()
            if len(raw) % 16:
                raise ValueError("无法核验 FG rockchip,pins 编码")
            relevant = any(int.from_bytes(raw[i:i+4], "big") == mapping["gpio_bank"] and
                           int.from_bytes(raw[i+4:i+8], "big") == mapping["gpio_offset"] for i in range(0, len(raw), 16))
        if relevant and (prop.parent / "phandle").is_file():
            ref = (prop.parent / "phandle").read_bytes()
            if len(ref) != 4:
                raise ValueError("无法核验 FG phandle")
            groups.add(ref)
    for refs in tree.rglob("pinctrl-0"):
        node = refs.parent
        disabled = False
        for ancestor in (node, *node.parents):
            if ancestor != tree and tree not in ancestor.parents:
                break
            status = ancestor / "status"
            if status.exists() and status.read_bytes().strip(b"\0\r\n ") not in (b"okay", b"ok"):
                disabled = True
                break
        if disabled:
            continue
        raw = refs.read_bytes()
        if len(raw) % 4:
            raise ValueError("无法核验 FG pinctrl 引用")
        if any(raw[i:i+4] in groups for i in range(0, len(raw), 4)):
            raise ValueError("FG 引脚已被启用的设备树节点占用：" + str(node.relative_to(tree)))


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value)


def _mounted_profiles(hats, installed):
    if not isinstance(installed, list) or len(installed) > 1:
        raise ValueError("首期仅支持一块标准插接 HAT")
    profiles = {p["id"]: p for p in hats}
    instances = {}
    for item in installed:
        if (not isinstance(item, dict) or set(item) - {"id", "profile_id", "upstream", "name"} or
                not {"id", "profile_id", "upstream"} <= set(item) or not _identifier(item.get("id"))):
            raise ValueError("invalid HAT instance")
        if "name" in item and (not isinstance(item["name"], str) or not 1 <= len(item["name"]) <= 64):
            raise ValueError("invalid HAT display name")
        if not _identifier(item["profile_id"]) or item["id"] in instances or item["profile_id"] not in profiles:
            raise ValueError("未知或重复 HAT，请从已安装的档案中选择")
        if item["upstream"] != {"board_header": "main-40pin", "wiring": "standard"}:
            raise ValueError("首期仅支持标准排针连接；自定义飞线尚未适配")
        instances[item["id"]] = profiles[item["profile_id"]]
    return instances


def resolve_topology(board, hats, topology):
    """Validate logical topology; runtime PWM readiness is checked separately."""
    require_board(board)
    if not isinstance(topology, dict) or set(topology) - {"schema", "hats", "bindings"}:
        raise ValueError("只接受 HAT 和接口绑定；主控身份由后端检测，不接受客户端指定")
    if topology.get("schema") != "zelux.hardware-topology/v1":
        raise ValueError("invalid topology schema")
    bindings = topology.get("bindings")
    if not isinstance(bindings, list) or len(bindings) > 8:
        raise ValueError("invalid connector bindings")
    instances = _mounted_profiles(hats, topology.get("hats"))
    resolved, occupied, devices = [], set(), set()
    pwm_owners = {}
    for binding in bindings:
        if not isinstance(binding, dict) or set(binding) != {"device_id", "hat_id", "connector", "usage", "tach"}:
            raise ValueError("invalid connector binding")
        if (not all(_identifier(binding[k]) for k in ("device_id", "hat_id", "connector", "usage"))
                or type(binding["tach"]) is not bool):
            raise ValueError("invalid connector binding")
        profile = instances.get(binding["hat_id"])
        connector = profile.get("connectors", {}).get(binding["connector"]) if profile else None
        if not connector:
            raise ValueError("未知 HAT 或接口")
        if binding["usage"] not in connector["usage"]:
            raise ValueError(f"{binding['connector']} 不支持 {binding['usage']}；用途为 " + ", ".join(connector["usage"]))
        if binding["usage"] != "fan-pwm-with-optional-tach":
            raise ValueError(f"{binding['connector']} 的设备绑定执行器尚未实现，不允许用风扇执行器代替")
        key = (binding["hat_id"], binding["connector"])
        if key in occupied or binding["device_id"] in devices:
            raise ValueError("接口或设备重复占用")
        occupied.add(key)
        devices.add(binding["device_id"])
        header = board["profile"].get("headers", {}).get("main-40pin", {})
        signals = connector["signals"]
        if "fan_signals" in connector:
            signals = {**{key: signals[key] for key in ("ground", "supply")},
                       **{role: signals[name] for role, name in connector["fan_signals"].items()}}
        pwm = header.get(str(signals["pwm"]["header_pin"]), {})
        tach = header.get(str(signals["tach"]["header_pin"]), {})
        if not pwm.get("pwm_pin_id") or (binding["tach"] and not tach.get("gpio_line")):
            raise ValueError(f"主控档案尚无 {binding['connector']} 所需功能映射")
        resource = pwm.get("pwm_channel_of", pwm["pwm_pin_id"])
        if resource in pwm_owners:
            raise ValueError(f"{pwm_owners[resource]} 和 {binding['connector']} 共用 PWM 通道，同一时间只能绑定一个接口")
        pwm_owners[resource] = binding["connector"]
        resolved.append({**binding, "profile_id": profile["id"], "pwm_pin_id": pwm["pwm_pin_id"],
                         "pwm": pwm, "tach_mapping": tach if binding["tach"] else None,
                         "signals": signals, "electrical": connector["electrical"]})
    return resolved
