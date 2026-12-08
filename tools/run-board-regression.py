#!/usr/bin/env python3
"""Run board integration regressions on Linux in sibling source checkouts.

Uses fake systemd/DT/sysfs fixtures only. Never installs, restarts, reboots or
sends servo commands. --require-dtc makes real overlay compilation mandatory.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--require-dtc", action="store_true")
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("run this suite on Linux (fanctl requires fcntl)")
    workspace = args.workspace.resolve()
    repos = ("zelux-device-image", "zelux-fan", "zelux-device-agent", "zelux-device-drivers", "zelux-studio", "zelux-protocol")
    for name in repos:
        if not (workspace / name).is_dir():
            parser.error("missing sibling repository: " + name)
    for command in ("bash", "node") + (("dtc", "fdtoverlay", "fdtget") if args.require_dtc else ()):
        if not shutil.which(command):
            parser.error("missing test dependency: " + command)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    env["PYTHONPATH"] = os.pathsep.join(str(workspace / p) for p in
        ("zelux-device-agent/software", "zelux-device-drivers/src"))
    commands = [
        [sys.executable, "-m", "unittest", "discover", "-s", "zelux-device-image/tests", "-q"],
        [sys.executable, "-m", "unittest", "discover", "-s", "zelux-fan/tests", "-q"],
        [sys.executable, "-m", "unittest", "zeluxd.tests.test_board_runtime", "zeluxd.tests.test_fan_cross_layer", "zeluxd.tests.test_fan_instance_api", "zeluxd.tests.test_hardware_topology", "-q"],
        [sys.executable, "-m", "unittest", "discover", "-s", "zelux-device-drivers/tests", "-p", "test_fan.py", "-q"],
        [sys.executable, "zelux-device-image/tools/validate-linux-payload.py"],
        [sys.executable, "zelux-protocol/tools/validate.py", "--schemas"],
        [sys.executable, "zelux-protocol/tools/test_hat_schema.py"],
        ["bash", "zelux-device-image/tests/test-fan-canonical.sh"],
    ]
    commands += [["node", str(path.relative_to(workspace))] for path in sorted((workspace / "zelux-studio/tools").glob("test-*.mjs"))]
    commands += [["bash", "-n", str(path.relative_to(workspace))] for path in (
        workspace / "zelux-device-image/install.sh", workspace / "zelux-device-image/build-image.sh",
        workspace / "zelux-device-image/build-from-armbian.sh", workspace / "zelux-device-image/overlay/usr/local/bin/zelux-firstboot",
        workspace / "zelux-device-image/overlay/usr/local/bin/zelux-deps")]
    failed = []
    for cmd in commands:
        print("RUN " + " ".join(cmd), flush=True)
        if subprocess.run(cmd, cwd=workspace, env=env).returncode:
            failed.append(cmd)
    if failed:
        print(f"FAILED: {len(failed)} test commands", file=sys.stderr)
        return 1
    print("PASS: board source regression. This is NOT physical board acceptance.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
