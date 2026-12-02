#!/usr/bin/env python3
"""Read Linux board metadata without opening UART/I2C/GPIO/PWM devices.

This is evidence collection, not wiring detection or permission to enable motion.
No subprocesses, services, export operations, configuration writes or bus scans.
"""
import argparse
import json
import re
from pathlib import Path


def text(path):
    try:
        return path.read_text("utf-8", errors="replace").replace("\0", "\n").strip()
    except OSError:
        return None


def node(path):
    try:
        return str(path.resolve()) if path.exists() else None
    except (OSError, RuntimeError):
        return None


def cells(path):
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) % 4:
        return None
    return [int.from_bytes(data[i:i + 4], "big") for i in range(0, len(data), 4)]


def pinmux_evidence(tree):
    """Resolve DT references only; these are not physical header pin numbers."""
    handles = {}
    for name in ("phandle", "linux,phandle"):
        for path in tree.rglob(name):
            values = cells(path)
            if values and len(values) == 1:
                handles[values[0]] = path.parent
    controllers = []
    for path in sorted(tree.rglob("*")):
        if not path.is_dir() or not re.match(r"(?:uart\d*|serial|(?:s_)?pwm\d*)@", path.name):
            continue
        groups = []
        for state in sorted(path.glob("pinctrl-*")):
            if not re.fullmatch(r"pinctrl-\d+", state.name):
                continue
            references = cells(state)
            resolved = []
            for handle in references or []:
                group = handles.get(handle)
                entry = {"phandle": handle, "node": None}
                if group is not None:
                    entry["node"] = "/" + group.relative_to(tree).as_posix()
                    for key in ("pins", "function", "allwinner,pins", "allwinner,function"):
                        value = text(group / key)
                        if value is not None:
                            entry[key] = value.splitlines()
                resolved.append(entry)
            groups.append({"property": state.name, "valid_cells": references is not None,
                           "groups": resolved})
        controllers.append({"node": "/" + path.relative_to(tree).as_posix(),
                            "status": text(path / "status"),
                            "pinctrl_names": (text(path / "pinctrl-names") or "").splitlines(),
                            "pinctrl": groups,
                            "bluetooth_child_present": any(
                                p.is_dir() and p.name.split("@")[0] == "bluetooth"
                                for p in path.iterdir())})
    return controllers


def collect(root=Path("/")):
    root = Path(root)
    tree = root / "proc/device-tree"
    if not tree.is_dir():
        tree = root / "sys/firmware/devicetree/base"
    aliases = {}
    if (tree / "aliases").is_dir():
        for path in sorted((tree / "aliases").iterdir()):
            if re.fullmatch(r"(?:serial|uart|pwm|i2c)\d+", path.name):
                aliases[path.name] = text(path)
    os_release = {}
    for line in (text(root / "etc/os-release") or "").splitlines():
        key, separator, value = line.partition("=")
        if separator and key in ("ID", "ID_LIKE", "VERSION_ID", "PRETTY_NAME"):
            os_release[key] = value.strip('"')
    serial = []
    for path in sorted((root / "sys/class/tty").glob("tty*")):
        if not re.fullmatch(r"tty(?:S|AS|AMA|USB|ACM|FIQ)\d+", path.name):
            continue
        serial.append({"device": "/dev/" + path.name,
                       "device_exists": (root / "dev" / path.name).exists(),
                       "of_node": node(path / "device/of_node"),
                       "driver": node(path / "device/driver")})
    pwm = []
    for path in sorted((root / "sys/class/pwm").glob("pwmchip*")):
        if not re.fullmatch(r"pwmchip\d+", path.name):
            continue
        pwm.append({"name": path.name, "npwm": text(path / "npwm"),
                    "of_node": node(path / "device/of_node"),
                    "driver": node(path / "device/driver")})
    gpio = []
    for path in sorted((root / "sys/class/gpio").glob("gpiochip*")):
        if not re.fullmatch(r"gpiochip\d+", path.name):
            continue
        gpio.append({"name": path.name, "label": text(path / "label"),
                     "base": text(path / "base"), "ngpio": text(path / "ngpio"),
                     "of_node": node(path / "device/of_node")})
    i2c = [{"device": "/dev/" + path.name, "name": text(path / "name"),
            "of_node": node(path / "device/of_node")}
           for path in sorted((root / "sys/class/i2c-dev").glob("i2c-*"))
           if re.fullmatch(r"i2c-\d+", path.name)]
    boot = {}
    # Whitelist only board/overlay keys; do not collect passwords/network settings.
    for name in ("armbianEnv.txt", "orangepiEnv.txt"):
        content = text(root / "boot" / name)
        if content is not None:
            values = {}
            for line in content.splitlines():
                key, separator, value = line.partition("=")
                if separator and key.strip() in ("fdtfile", "overlay_prefix", "overlays", "user_overlays"):
                    values[key.strip()] = value.strip()
            boot[name] = values
    return {"schema": "zelux.board-observation/v1", "read_only": True,
            "pin_compatibility_verified": False,
            "model": text(tree / "model"),
            "compatible": (text(tree / "compatible") or "").splitlines(),
            "kernel": text(root / "proc/sys/kernel/osrelease"), "os": os_release,
            "console_arguments": [item for item in (text(root / "proc/cmdline") or "").split()
                if item.startswith(("console=", "earlycon", "earlyprintk"))],
            "aliases": aliases, "device_tree_pinmux": pinmux_evidence(tree),
            "serial": serial, "pwm": pwm, "gpio": gpio,
            "i2c": i2c, "boot": boot,
            "extlinux_present": (root / "boot/extlinux/extlinux.conf").is_file()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/"), help="staged rootfs for offline tests")
    args = parser.parse_args()
    print(json.dumps(collect(args.root), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
