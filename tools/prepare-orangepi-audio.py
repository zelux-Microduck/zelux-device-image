#!/usr/bin/env python3
"""Prepare (without installing) D1 AIC3104 modules and an Orange Pi audio overlay."""
import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile


TOOLS = Path(__file__).resolve().parent
DTS = TOOLS.parent / "device-tree/overlays/sun60i-a733-d1-aic3104.dts"
VENDORED = TOOLS.parent / "vendor-source"
LIVE = Path("/sys/firmware/devicetree/base")
RELEASE = "6.6.98-vendor-sun60iw2"


def strings(path):
    return path.read_bytes().rstrip(b"\0").decode().split("\0")


def active(node):
    status = node / "status"
    return not status.exists() or strings(status)[0] in ("ok", "okay")


def symbol(name):
    path = strings(LIVE / "__symbols__" / name)[0]
    node = LIVE / path.lstrip("/")
    if not path.startswith("/") or not node.is_dir():
        raise ValueError(f"Unresolved device-tree symbol: {name}")
    return node


def check_overlay(work):
    if "xunlong,orangepi-zero3w" not in strings(LIVE / "compatible"):
        raise ValueError("Expected an Orange Pi Zero 3W")
    if active(symbol("twi1")):
        raise ValueError("TWI1 is enabled; verify the PB7/PB8 pin multiplexing first")
    if active(symbol("i2s0_plat")) or (LIVE / "sound-aic3104").exists():
        raise ValueError("I2S0 already enabled or sound-aic3104 already described; inspect current wiring")
    machine = symbol("i2s0_mach")
    if active(machine) and strings(machine / "soundcard-mach,name") != ["allwinner-ac101"]:
        raise ValueError("Unexpected active I2S0 machine card")
    bus = symbol("twi0")
    for child in bus.iterdir():
        reg = child / "reg"
        if child.is_dir() and reg.is_file() and int.from_bytes(reg.read_bytes(), "big") == 0x18:
            raise ValueError(f"I2C address 0x18 already described at {child.name}")
    for key, pins, function in (
        ("twi0_pins_default", {"PB2", "PB3"}, "twi0"),
        ("i2s0_pins_b", {"PB5"}, "i2s0_bclk"),
        ("i2s0_pins_c", {"PB6"}, "i2s0_lrck"),
        ("i2s0_pins_d", {"PB8"}, "i2s0_din0"),
        ("i2s0_pins_e", {"PB7"}, "i2s0_dout0"),
    ):
        group = symbol(key)
        if set(strings(group / "pins")) != pins or strings(group / "function") != [function]:
            raise ValueError(f"Unexpected signal mapping in {key}")
    if (bus / "pinctrl-0").read_bytes() != (symbol("twi0_pins_default") / "phandle").read_bytes():
        raise ValueError("TWI0 uses a different pin mapping")

    current = work / "running.dtb"
    applied = work / "audio-preview.dtb"
    overlay = work / DTS.with_suffix(".dtbo").name
    # The running tree includes bootloader fixups and previously applied UART/PWM overlays.
    for args in (["dtc", "-q", "-I", "fs", "-O", "dtb", "-o", current, LIVE],
                 ["dtc", "-@", "-I", "dts", "-O", "dtb", "-o", overlay, DTS],
                 ["fdtoverlay", "-i", current, "-o", applied, overlay]):
        subprocess.run(args, check=True)
    name = subprocess.check_output(["fdtget", "-t", "s", applied, "/sound-aic3104", "soundcard-mach,name"], text=True)
    if name.strip() != "aic3104":
        raise ValueError("Candidate did not create the expected sound card")
    print("DT: audio overlay merged in a temporary copy of the running tree.", flush=True)
    return overlay


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-tree", type=Path, default=VENDORED)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="check prerequisites and preview the overlay (default)")
    mode.add_argument("--output", type=Path, help="also build candidate artifacts into a new directory")
    args = parser.parse_args()
    if platform.release() != RELEASE or platform.machine() != "aarch64":
        raise ValueError(f"This candidate targets arm64 {RELEASE}; found {platform.machine()} {platform.release()}")
    if args.source_tree.resolve() == VENDORED.resolve():
        subprocess.run([sys.executable, TOOLS / "fetch-orangepi-aic3x.py", "--verify", VENDORED], check=True)
    build = [sys.executable, str(TOOLS / "build-orangepi-aic3x.py"), "--source-tree", str(args.source_tree)]
    preflight = subprocess.run([*build, "--check"])
    output = args.output.resolve() if args.output else None
    if output and os.path.lexists(output):
        raise ValueError(f"Output already exists: {output}")
    with tempfile.TemporaryDirectory(dir=output.parent if output else None, prefix="zelux-audio-") as tmp:
        work = Path(tmp)
        overlay = check_overlay(work)
        if preflight.returncode:
            return preflight.returncode
        if output:
            candidate = work / "candidate"
            subprocess.run([*build, "--output", candidate], check=True)
            overlay.rename(candidate / overlay.name)
            candidate.rename(output)
            print(f"Built candidate at {output}. No modules installed or boot settings changed.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Audio preparation failed: {exc}")
