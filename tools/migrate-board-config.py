#!/usr/bin/env python3
"""Preview/import the SAME robot's configuration onto a different controller.

No service startup, EEPROM writes, motion, boot edits or model copying. The source
is a rootfs-shaped local backup, never a hostname/SSH command. Preview is default.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tomllib


def profile_module():
    for path in (Path(__file__).resolve().parents[1] / "overlay/usr/local/lib/zelux/board_profile.py",
                 Path("/usr/local/lib/zelux/board_profile.py")):
        if path.is_file():
            spec = importlib.util.spec_from_file_location("migration_board_profile", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise ValueError("board profile library is missing")


def safe_path(root, relative):
    path = root / relative
    if any(p.is_symlink() for p in (path, *path.parents) if p != root.parent):
        raise ValueError("symlink configuration paths are not accepted: " + relative)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("configuration path escapes root")
    return path


def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def write_atomic(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".zelux-migrate-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.chmod(temp, mode)
            if path.exists() and os.name == "posix" and os.geteuid() == 0:
                previous = path.stat()
                os.chown(temp, previous.st_uid, previous.st_gid)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def plan(source, target, board_id, profiles, servo_port=None, i2c_bus=None):
    board = profile_module()
    catalog = board.hardware_catalog()
    detected = catalog.detect_board(profiles, target, check_selection=False)
    catalog.require_board(detected)
    if board_id not in ("auto", detected["id"]):
        raise ValueError("target Board must match automatic detection")
    board_id = detected["id"]
    source, target = Path(source).resolve(), Path(target).resolve()
    if source == target:
        raise ValueError("source and target must differ")
    board = profile_module()
    data = board.validate(board.read_json(Path(profiles) / (board_id + ".json")))
    data = json.loads(json.dumps(data))
    settings = dict(data["defaults"])
    if servo_port is not None:
        settings["servo_port"] = servo_port
    if i2c_bus is not None:
        settings["i2c_bus"] = i2c_bus
    data["settings"] = settings
    board.validate(data)
    if data["status"] == "pending" or not settings["servo_port"]:
        raise ValueError("target board needs an implemented profile and explicit serial wiring")
    # Target local network/auth/hostname remain authoritative. Only source robot
    # configuration and committed servo calibration move across board boundaries.
    old_robot = safe_path(source, "etc/robot/robotd.toml").read_text("utf-8")
    old_params = tomllib.loads(old_robot)
    if not isinstance(old_params.get("bus"), dict):
        raise ValueError("source robot configuration has no [bus]")
    imu_source = old_params["bus"].get("imu", {}).get("source")
    if imu_source is not None and imu_source not in ("imu-dxl", "none", "disabled"):
        raise ValueError("non-serial IMU requires an explicit target-board mapping; refusing to copy old I2C wiring")
    robot = board.replace_key(old_robot, "bus", "port", json.dumps(settings["servo_port"]))
    robot = board.replace_key(robot, "policy", "enabled", "false")
    target_agent = safe_path(target, "etc/zelux/zelux.toml")
    agent = target_agent.read_text("utf-8")
    agent = board.replace_key(agent, "servo", "port", json.dumps(settings["servo_port"]))
    agent = board.replace_key(agent, "i2c", "bus", str(settings["i2c_bus"] if settings["i2c_bus"] is not None else -1))
    if "bus" in tomllib.loads(agent).get("tof", {}):
        agent = board.replace_key(agent, "tof", "bus", str(settings["i2c_bus"] if settings["i2c_bus"] is not None else -1))
    source_agent_path = safe_path(source, "etc/zelux/zelux.toml")
    source_agent = tomllib.loads(source_agent_path.read_text("utf-8")) if source_agent_path.exists() else {}
    for key in ("baud", "ids"):
        value = source_agent.get("servo", {}).get(key)
        if value is not None:
            if (key == "baud" and (type(value) is not int or value <= 0)) or (
                    key == "ids" and (not isinstance(value, list) or not value or
                    any(type(v) is not int or not 1 <= v <= 253 for v in value) or len(set(value)) != len(value))):
                raise ValueError("invalid source servo " + key)
            agent = board.replace_key(agent, "servo", key, json.dumps(value))
    # Do not reactivate source GPIO/PWM or old chip numbers on the target.
    inventory = safe_path(target, "var/lib/zelux-fan/inventory.json")
    if inventory.exists():
        current = json.loads(inventory.read_text("utf-8"))
        if current.get("instances"):
            raise ValueError("target fan inventory must be empty; migrate fan wiring separately in Studio")
    if tomllib.loads(agent).get("fan", {}).get("channel"):
        raise ValueError("target legacy fan channels must be removed explicitly before board migration")
    rules = f'SUBSYSTEM=="tty", KERNEL=="{Path(settings["servo_port"]).name}", GROUP="robot", MODE="0660"\n'
    if not settings["servo_port"].startswith("/dev/tty"):
        rules = "# Persistent serial paths require separately verified udev permissions.\n"
    if settings["i2c_bus"] is not None:
        rules += f'SUBSYSTEM=="i2c-dev", KERNEL=="i2c-{settings["i2c_bus"]}", GROUP="zelux", MODE="0660"\n'
    contents = {"etc/robot/robotd.toml": robot, "etc/zelux/zelux.toml": agent,
                board.SELECTION: json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                "etc/udev/rules.d/99-zelux.rules": rules}
    source_topology = safe_path(source, "var/lib/zelux/hardware-topology.json")
    if source_topology.exists():
        saved = json.loads(source_topology.read_text("utf-8"))
        logical = {key: saved[key] for key in ("schema", "hats", "bindings")}
        hats_dir = Path(profiles).parent / "hats"
        catalog.resolve_topology(detected, catalog.hat_catalog(hats_dir), logical)
        candidate = {"topology": logical, "electrical_confirmed": False}
        if logical["bindings"]:
            old_inventory = json.loads(safe_path(source, "var/lib/zelux-fan/inventory.json").read_text("utf-8"))
            identifier = logical["bindings"][0]["device_id"]
            instance = next((i for i in old_inventory["instances"] if i["id"] == identifier), None)
            if instance is None:
                raise ValueError("source HAT binding has no fan instance")
            candidate["fan"] = {k: instance[k] for k in ("name", "period_ns", "pulses_per_rev")}
            candidate["fan"]["active_low"] = instance.get("active_low", False)
        target_topology = safe_path(target, "var/lib/zelux/hardware-topology.json")
        if target_topology.exists():
            current = json.loads(target_topology.read_text("utf-8"))
            if current.get("hats") or current.get("bindings"):
                raise ValueError("target HAT topology is nonempty; reconcile it explicitly before migration")
        contents["var/lib/zelux/hardware-draft.json"] = json.dumps(candidate, ensure_ascii=False, indent=2) + "\n"
    for name in ("servo_calib.json",):
        relative = "var/lib/zelux/" + name
        path = safe_path(source, relative)
        if path.exists():
            content = path.read_text("utf-8")
            if not isinstance(json.loads(content), dict):
                raise ValueError("invalid committed servo calibration")
            contents[relative] = content
    if source_agent.get("system", {}).get("state_dir", "/var/lib/zelux") != "/var/lib/zelux":
        raise ValueError("custom source state_dir requires explicit calibration export")
    if tomllib.loads(agent).get("system", {}).get("state_dir", "/var/lib/zelux") != "/var/lib/zelux":
        raise ValueError("custom target state_dir requires explicit calibration import")
    writes = {}
    for relative, text in contents.items():
        path = safe_path(target, relative)
        before = path.read_bytes() if path.exists() else None
        after = text.encode("utf-8")
        if before != after:
            writes[relative] = (before, after)
    return {"schema": "zelux.board-migration/v1", "source": str(source), "target": str(target),
            "board": board_id, "identity_fingerprint": detected["fingerprint"], "profiles": str(Path(profiles).resolve()),
            "policy_enabled": False, "settings": settings,
            "files": {name: {"before_sha256": digest(a), "after_sha256": digest(b)} for name, (a, b) in writes.items()},
            "not_migrated": ["auth/network/hostname", "fan inventory and GPIO numbers", "servo drafts/center undo backups", "model binaries", "UART console configuration"]}, writes


def _apply(report, writes, *, same_robot=False, power_disconnected=False):
    if not same_robot or not power_disconnected:
        raise ValueError("--same-robot and --servo-power-disconnected are required")
    root = Path(report["target"])
    board = profile_module()
    identity = board.hardware_catalog().detect_board(report["profiles"], root, check_selection=False)
    board.hardware_catalog().require_board(identity)
    if identity["fingerprint"] != report["identity_fingerprint"]:
        raise ValueError("target identity changed since preview")
    if root == Path("/").resolve():
        if os.name != "posix" or os.geteuid() != 0:
            raise ValueError("live migration requires Linux root")
        if platform.machine() not in ("aarch64", "arm64"):
            raise ValueError("live migration requires ARM64")
        tree = root / "proc/device-tree"
        compatible = (tree / "compatible").read_bytes().decode("ascii").split("\0")
        profile = board.read_json(root / "usr/share/zelux/boards" / (report["board"] + ".json"))
        if profile["compatible"] and not set(profile["compatible"]) & set(compatible):
            raise ValueError("target device-tree does not match requested board")
        for unit in ("robotd.service", "zeluxd.service", "zelux-fand.service"):
            result = subprocess.run(["systemctl", "show", unit, "-p", "ActiveState", "-p", "MainPID"],
                                    capture_output=True, text=True, timeout=15)
            fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
            if result.returncode or fields.get("ActiveState") not in ("inactive", "failed") or fields.get("MainPID") != "0":
                raise ValueError("stop service before migration: " + unit)
        board.assert_serial_console_free(report["settings"]["servo_port"], root)
        owners = subprocess.run(["fuser", report["settings"]["servo_port"]], capture_output=True, text=True, timeout=15)
        if owners.returncode != 1 or owners.stdout.strip() or owners.stderr.strip():
            raise ValueError("target UART must exist and have no owners; fuser check did not pass")
    # Optimistic concurrency guard; preview must not overwrite intervening edits.
    for relative, (before, _) in writes.items():
        path = safe_path(root, relative)
        if (path.read_bytes() if path.exists() else None) != before:
            raise ValueError("configuration changed since preview: " + relative)
    backup = safe_path(root, "var/lib/zelux/backup/board-migration-" + str(time.time_ns()))
    backup.mkdir(parents=True, mode=0o700)
    for relative, (before, _) in writes.items():
        if before is not None:
            path = backup / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(before)
            path.chmod(0o600)
    changed = []
    modes = {relative: (safe_path(root, relative).stat().st_mode & 0o777) if before is not None else 0o644
             for relative, (before, _) in writes.items()}
    try:
        for relative, (_, after) in writes.items():
            path = safe_path(root, relative)
            write_atomic(path, after, modes[relative])
            changed.append(relative)
        write_atomic(backup / "receipt.json", json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8"), 0o600)
    except OSError:
        for relative in reversed(changed):
            before = writes[relative][0]
            path = safe_path(root, relative)
            if before is None:
                path.unlink()
            else:
                write_atomic(path, before, modes[relative])
        raise
    return str(backup)


def apply(report, writes, *, same_robot=False, power_disconnected=False):
    if not same_robot or not power_disconnected:
        raise ValueError("--same-robot and --servo-power-disconnected are required")
    if os.name != "posix":  # Only offline fixture roots are accepted on Windows.
        return _apply(report, writes, same_robot=same_robot, power_disconnected=power_disconnected)
    import fcntl
    lock = safe_path(Path(report["target"]), "run/zelux-config-migrate.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("another configuration migration is active") from None
        return _apply(report, writes, same_robot=same_robot, power_disconnected=power_disconnected)
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--root", type=Path, default=Path("/"))
    parser.add_argument("--board", default="auto", help="deprecated: expected identity assertion only; target is detected automatically")
    parser.add_argument("--profiles", type=Path, default=Path("/usr/share/zelux/boards"))
    parser.add_argument("--servo-port")
    parser.add_argument("--i2c-bus", type=int)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--same-robot", action="store_true")
    parser.add_argument("--servo-power-disconnected", action="store_true")
    args = parser.parse_args()
    try:
        report, writes = plan(args.source_root, args.root, args.board, args.profiles, args.servo_port, args.i2c_bus)
        if args.apply:
            report["backup"] = apply(report, writes, same_robot=args.same_robot,
                                     power_disconnected=args.servo_power_disconnected)
        report["mode"] = "applied" if args.apply else "preview"
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
