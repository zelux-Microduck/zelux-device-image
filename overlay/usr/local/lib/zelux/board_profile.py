#!/usr/bin/env python3
"""Board selection and rootfs configuration; never starts services or touches hardware."""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import tempfile
import tomllib
from pathlib import Path

SCHEMA = "zelux.board-profile/v1"
SELECTION = "etc/zelux/board.json"
PROFILES = "usr/share/zelux/boards"
RADXA_PWM = "radxa-zero3-armbian-rk35xx-pwm.v1"
ORANGE_PWM = "orangepi-zero3w-armbian-sun60iw2-pwm.v1"


def read_json(path):
    return json.loads(Path(path).read_text("utf-8"))


def hardware_catalog():
    import importlib.util
    spec = importlib.util.spec_from_file_location("zelux_hardware_catalog", Path(__file__).with_name("hardware_catalog.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate(data):
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError("invalid board profile schema")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", data.get("id", "")):
        raise ValueError("invalid board id")
    if data.get("status") not in ("supported", "manual", "pending"):
        raise ValueError("invalid board status")
    if data.get("architecture") != "aarch64":
        raise ValueError("only aarch64 runtime is supported")
    if not isinstance(data.get("compatible"), list) or not all(
            isinstance(item, str) for item in data["compatible"]):
        raise ValueError("invalid device-tree compatible list")
    if data.get("pwm_setup") not in (None, RADXA_PWM, ORANGE_PWM):
        raise ValueError("no implementation for this PWM setup backend")
    if data.get("pwm_setup") == RADXA_PWM and data["id"] != "radxa-zero3w":
        raise ValueError("Radxa PWM mapping cannot be assigned to another board")
    if data.get("pwm_setup") == ORANGE_PWM and data["id"] != "orangepi-zero3w":
        raise ValueError("Orange Pi PWM mapping cannot be assigned to another board")
    if type(data.get("legacy_wifi_recovery")) is not bool:
        raise ValueError("invalid WiFi recovery capability")
    if data["legacy_wifi_recovery"] and data["id"] != "radxa-zero3w":
        raise ValueError("Radxa WiFi recovery cannot be assigned to another board")
    settings = data.get("settings", data.get("defaults"))
    if not isinstance(settings, dict):
        raise ValueError("missing board settings")
    if not {"servo_port", "i2c_bus"} <= settings.keys():
        raise ValueError("board settings require explicit serial and I2C entries")
    port, bus = settings.get("servo_port"), settings.get("i2c_bus")
    if port is not None and (not isinstance(port, str) or not re.fullmatch(
            r"/dev/(?:tty[A-Za-z0-9_-]+|serial/by-id/[A-Za-z0-9_.:+-]+|zelux-servo)", port)):
        raise ValueError("servo_port must be a safe absolute serial device path")
    if bus is not None and (type(bus) is not int or not 0 <= bus <= 255):
        raise ValueError("i2c_bus must be 0..255 or null")
    return data


def selected(root=Path("/")):
    path = Path(root) / SELECTION
    if not path.exists():
        return None
    data = validate(read_json(path))
    if data["status"] == "pending" or not data.get("settings", {}).get("servo_port"):
        raise ValueError("selected board is not configured")
    return data


def toml(path):
    if not path.exists():
        return {}
    return tomllib.loads(path.read_text("utf-8"))


def assert_serial_console_free(port, root=Path("/")):
    """Read-only guard; changing boot arguments requires a separate explicit step."""
    root = Path(root)
    device = (root / port.lstrip("/")).resolve().name
    cmdline = root / "proc/cmdline"
    if not cmdline.is_file():
        raise ValueError("cannot verify serial console: /proc/cmdline is unavailable")
    arguments = cmdline.read_text("utf-8").split()
    conflicts = [arg for arg in arguments
                 if arg.startswith("console=") and arg.split("=", 1)[1].split(",")[0] == device]
    # UART0 early output may not appear in the regular console= list.
    if device == "ttyS0":
        conflicts += [arg for arg in arguments if arg.startswith(("earlycon", "earlyprintk"))]
    active = root / "sys/class/tty/console/active"
    if active.is_file() and device in active.read_text("utf-8").split():
        conflicts.append("active console=" + device)
    if conflicts:
        raise ValueError("servo UART is a system console: " + ", ".join(conflicts)
                         + "; disable serial/early console and getty, then reboot before installation")


def resolve(profiles, root=Path("/"), board="auto", servo_port=None, i2c_bus=None,
            check_identity=False):
    root = Path(root)
    existing = selected(root)
    if check_identity:
        catalog = hardware_catalog()
        detected = catalog.detect_board(profiles, root)
        catalog.require_board(detected)
        if board not in ("auto", detected["id"]):
            raise ValueError("--board is an identity assertion only; it cannot override detected hardware")
        board = detected["id"]
    ids = []
    tree = root / "proc/device-tree"
    if (tree / "compatible").exists():
        ids = (tree / "compatible").read_bytes().decode("utf-8", "replace").strip("\0").split("\0")
    if board == "auto":
        if existing:
            board = existing["id"]
        else:
            model = (tree / "model").read_bytes().decode("utf-8", "replace") if (tree / "model").exists() else ""
            candidates = [validate(read_json(p)) for p in sorted(Path(profiles).glob("*.json"))]
            matches = [p for p in candidates if p["status"] == "supported" and set(ids) & set(p["compatible"])]
            if "zero3e" in re.sub(r"[^a-z0-9]", "", model.lower()):
                matches = []
            if len(matches) != 1:
                raise ValueError("board not identified; select --board generic-linux --servo-port /dev/… after verifying wiring")
            board = matches[0]["id"]
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", board):
        raise ValueError("invalid board id")
    data = copy.deepcopy(validate(read_json(Path(profiles) / (board + ".json"))))
    if data["id"] != board:
        raise ValueError("board filename/id mismatch")
    if data["status"] == "pending":
        raise ValueError(f"{board}: hardware profile is pending validation; use generic-linux with explicit verified wiring for bring-up")
    if existing and existing["id"] != board:
        raise ValueError("board changes require a separate migration; refusing to replace the selected board")
    if check_identity and data["compatible"]:
        model = (tree / "model").read_bytes().decode("utf-8", "replace") if (tree / "model").exists() else ""
        rejected_variant = data["id"] == "radxa-zero3w" and any(
            "zero3e" in re.sub(r"[^a-z0-9]", "", item.lower()) for item in [model, *ids])
        if rejected_variant or not set(ids) & set(data["compatible"]):
            raise ValueError("selected board does not match device-tree compatible")
    settings = dict(existing["settings"] if existing else data["defaults"])
    agent = toml(root / "etc/zelux/zelux.toml")
    robot = toml(root / "etc/robot/robotd.toml")
    # Existing local wiring is authoritative. This is not a calibration migration.
    ports = {p for p in (agent.get("servo", {}).get("port"), robot.get("bus", {}).get("port")) if p}
    if len(ports) > 1:
        raise ValueError("Agent and robotd serial ports disagree; reconcile local configuration first")
    local_port = next(iter(ports), None)
    if servo_port is not None and local_port and servo_port != local_port:
        raise ValueError("refusing to overwrite existing serial configuration")
    settings["servo_port"] = servo_port or local_port or settings.get("servo_port")
    # Match the launcher's legacy ToF override before the shared I2C field.
    local_bus_present = "bus" in agent.get("tof", {}) or "bus" in agent.get("i2c", {})
    local_bus = agent.get("tof", {}).get("bus", agent.get("i2c", {}).get("bus"))
    if local_bus == -1:
        local_bus = None
    if i2c_bus is not None and local_bus_present and i2c_bus != local_bus:
        raise ValueError("refusing to overwrite existing I2C configuration")
    if i2c_bus is not None or local_bus_present:
        settings["i2c_bus"] = i2c_bus if i2c_bus is not None else local_bus
    data["settings"] = settings
    validate(data)
    if not settings.get("servo_port"):
        raise ValueError("this board requires an explicit --servo-port; no Radxa UART fallback")
    if check_identity:
        assert_serial_console_free(settings["servo_port"], root)
    return data


def replace_key(text, table, key, value):
    """Replace only the named scalar; keep all unrelated TOML and comments intact."""
    tomllib.loads(text)
    lines = text.splitlines(keepends=True)
    active, found = False, False
    for index, line in enumerate(lines):
        if re.match(r"^\s*\[", line):
            if active and not found:
                lines.insert(index, f"{key} = {value}\n")
                return "".join(lines)
            active = line.strip() == f"[{table}]"
        if active and re.match(rf"^\s*{re.escape(key)}\s*=", line):
            lines[index] = f"{key} = {value}\n"
            found = True
    result = "".join(lines)
    if not found:
        result += ("\n" if active else f"\n[{table}]\n") + f"{key} = {value}\n"
    tomllib.loads(result)
    return result


def atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".zelux-board-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def apply(data, root, agent_template, robot_template):
    """Preflight all content before writing. Existing robot/Agent configs never change."""
    root = Path(root)
    validate(data)
    if data["status"] == "pending" or not data.get("settings", {}).get("servo_port"):
        raise ValueError("cannot apply an unconfigured board profile")
    old = selected(root)
    if old and old["id"] != data["id"]:
        raise ValueError("refusing board migration")
    settings = data["settings"]
    port = settings["servo_port"]
    bus = settings["i2c_bus"]
    writes = {}
    for relative, template, table in (
            ("etc/zelux/zelux.toml", agent_template, "servo"),
            ("etc/robot/robotd.toml", robot_template, "bus")):
        path = root / relative
        if path.exists():
            current = toml(path)
            if current.get(table, {}).get("port") != port:
                raise ValueError(f"existing {relative} serial port disagrees with board selection")
            if table == "servo":
                local_bus = current.get("tof", {}).get("bus", current.get("i2c", {}).get("bus"))
                if local_bus is not None and local_bus != (bus if bus is not None else -1):
                    raise ValueError("existing Agent I2C bus disagrees with board selection")
            continue
        text = replace_key(Path(template).read_text("utf-8"), table, "port", json.dumps(port))
        if table == "servo":
            text = replace_key(text, "i2c", "bus", str(bus if bus is not None else -1))
        writes[path] = text
    rules = ["# Generated from selected board; no PWM sysfs permissions.\n"]
    # robotd opens the bus as its service user; Agent accesses it only through IPC.
    if re.fullmatch(r"/dev/tty[A-Za-z0-9_-]+", port):
        rules.append(f'SUBSYSTEM=="tty", KERNEL=="{Path(port).name}", GROUP="robot", MODE="0660"\n')
    if bus is not None:
        rules.append(f'SUBSYSTEM=="i2c-dev", KERNEL=="i2c-{bus}", GROUP="zelux", MODE="0660"\n')
    writes[root / "etc/udev/rules.d/99-zelux.rules"] = "".join(rules)
    writes[root / SELECTION] = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    for path, text in writes.items():
        atomic(path, text)


def runtime_env(data):
    validate(data)
    env = {
        "ZELUX_MODE": "linux",
        "ZELUX_BOARD_ID": data["id"],
        "ZELUX_BOARD_NAME": data["name"],
        "ZELUX_PWM_SETUP_PROFILE": data.get("pwm_setup") or "",
        "ZELUX_SERVO_PORT": data["settings"]["servo_port"],
        "ZELUX_I2C_BUS": str(data["settings"]["i2c_bus"] if data["settings"]["i2c_bus"] is not None else -1),
    }
    # Runtime policy also applies to board selections saved by older images.
    if data["id"] == "orangepi-zero3w":
        env["ZELUX_PIPER_CPUS"] = "0,1"
    return env


def wifi_recovery_allowed(root=Path("/")):
    root = Path(root)
    board = selected(root)
    if board is not None:
        return board["id"] == "radxa-zero3w" and board["legacy_wifi_recovery"]
    # Legacy image without selection: require physical board identity, never hostname.
    tree = root / "proc/device-tree"
    try:
        model = re.sub(r"[^a-z0-9]", "", (tree / "model").read_text().lower())
        ids = (tree / "compatible").read_bytes().decode().split("\0")
    except OSError:
        return False
    return "zero3e" not in model and bool(set(ids) & {
        "radxa,zero3", "radxa,zero3-aic8800ds2", "radxa,zero-3w"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profiles", type=Path, default=Path("/") / PROFILES)
    parser.add_argument("--root", type=Path, default=Path("/"))
    parser.add_argument("--board", default="auto", help="expected identity assertion on live systems; static profile only for offline image construction")
    parser.add_argument("--servo-port")
    parser.add_argument("--i2c-bus", type=int)
    parser.add_argument("--check-identity", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--agent-template", type=Path)
    parser.add_argument("--robot-template", type=Path)
    args = parser.parse_args()
    try:
        if args.list:
            result = [validate(read_json(p)) for p in sorted(args.profiles.glob("*.json"))]
        else:
            result = resolve(args.profiles, args.root, args.board, args.servo_port,
                             args.i2c_bus, args.check_identity or args.root.resolve() == Path("/"))
            if args.apply:
                if not args.agent_template or not args.robot_template:
                    parser.error("--apply requires both templates")
                apply(result, args.root, args.agent_template, args.robot_template)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(2, f"board profile: {exc}\n")


if __name__ == "__main__":
    main()
