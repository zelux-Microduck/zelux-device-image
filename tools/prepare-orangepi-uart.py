#!/usr/bin/env python3
"""ZELUX_BOARD_INIT_TOOL_V1: explicit UART0 preparation and post-boot verification.

Never initializes motors, starts robotd, changes partitions or configures networking.
Reboot requires both an explicit option and confirmation that servo power is disconnected.
"""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

STATE = "var/lib/zelux/board-init/state.json"
PROGRAM = "usr/local/sbin/zelux-board-init"
VERIFY_UNIT = "zelux-board-init-verify.service"
GETTYS = ("serial-getty@ttyS0.service", "getty@ttyS0.service")
LEGACY_UART_OVERLAY = "sun60i-a733-uart0-pb9-pb10"
UART_OVERLAY = "sun60i-a733-uart0-pb9-pb10-r2"
UART_ARTIFACT = "boot/overlay-user/" + UART_OVERLAY + ".dtbo"
# Vendor Linux 2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f (non-FPGA).
# CCU 46=APB_UART, 5=PLL_PERI0_480M. The APB clock is shared by UART0..6.
# Applied at BOOT ONLY, never to a live UART (including Bluetooth UART1).
UART_DTS = '''// SPDX-License-Identifier: GPL-2.0
// Orange Pi Zero 3W HAT physical 8/10 = PB9/PB10; vendor commit
// 2ac08e8c7cdc28abbdc5c9a9dd812f887ae9c79f (non-FPGA).
/dts-v1/;
/plugin/;
/ { compatible = "xunlong,orangepi-zero3w"; };
&uart0_pins_active {
    pins = "PB9", "PB10";
    function = "uart0";
    drive-strength = <10>;
    bias-pull-up;
};
&uart0_pins_sleep {
    pins = "PB9", "PB10";
    function = "gpio_in";
    bias-pull-up;
};
&uart0 {
    pinctrl-names = "default", "sleep";
    pinctrl-0 = <&uart0_pins_active>;
    pinctrl-1 = <&uart0_pins_sleep>;
    // Vendor uart-ng reads this and requests its parent rate before caching uartclk.
    clock-frequency = <48000000>;
    status = "okay";
};
// UART1 (Bluetooth) shares APB-UART. Request the SAME rate, not a second rate.
// Leave its pins, flow control and enable state unchanged.
&uart1 { clock-frequency = <48000000>; };
// Configure at the clock provider before UART consumers cache their rates.
&ccu {
    // Shared clock: 480MHz / 10 = 48MHz; exact 1Mbps and 1.5Mbps divisors.
    assigned-clocks = <&ccu 46>;
    assigned-clock-parents = <&ccu 5>;
    assigned-clock-rates = <48000000>;
};
'''
SERVICE_TEXT = '''# Managed by ZELUX board-init v1
[Unit]
Description=Verify ZELUX UART0 preparation after boot (no motor commands)
After=local-fs.target
Before=robotd.service zeluxd.service
ConditionPathExists=/var/lib/zelux/board-init/state.json

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/zelux-board-init --verify --record
User=root
Group=root
UMask=0077
TimeoutStartSec=90

[Install]
WantedBy=multi-user.target
'''


def command(arguments):
    try:
        return subprocess.run(arguments, capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("cannot run " + arguments[0] + ": " + str(exc)) from None


def checked(arguments, run):
    result = run(arguments)
    if result.returncode:
        raise ValueError("command failed: " + " ".join(arguments) + ": " + result.stderr.strip()[:500])
    return result.stdout


def service_status(name, run):
    result = run(["systemctl", "show", name, "--property=LoadState",
                  "--property=UnitFileState", "--property=ActiveState", "--property=MainPID"])
    values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if result.returncode and values.get("LoadState") != "not-found":
        raise ValueError("cannot query systemd status: " + name + ": " + result.stderr.strip()[:500])
    if not {"LoadState", "UnitFileState", "ActiveState", "MainPID"} <= values.keys():
        raise ValueError("incomplete systemd status: " + name)
    return values


def uart_owners(run):
    result = run(["fuser", "/dev/ttyS0"])
    if result.returncode == 1 and not result.stdout.strip() and not result.stderr.strip():
        return []
    if result.returncode != 0:
        raise ValueError("cannot determine UART owners: " + result.stderr.strip()[:500])
    if not result.stdout.split() or not all(p.isdecimal() for p in result.stdout.split()):
        raise ValueError("unexpected fuser output; UART ownership is unknown")
    return [int(p) for p in result.stdout.split()]


def atomic_bytes(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".zelux-init-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_state(root, state):
    atomic_bytes(Path(root) / STATE, (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode())


def load_state(root):
    path = Path(root) / STATE
    if path.is_symlink():
        raise ValueError("refusing a symlink initialization state")
    if not path.exists():
        return None
    value = json.loads(path.read_text("utf-8"))
    if not isinstance(value, dict) or value.get("schema") != "zelux.board-initialization/v1":
        raise ValueError("unrecognized initialization state; preserve it for inspection")
    if value.get("status") not in ("preparing", "pending_reboot", "verified", "verification_failed", "failed"):
        raise ValueError("unrecognized initialization phase; preserve it for inspection")
    return value


def boot_id(root):
    value = (Path(root) / "proc/sys/kernel/random/boot_id").read_text("ascii").strip()
    if not value:
        raise ValueError("boot ID is unavailable")
    return value


@contextlib.contextmanager
def workflow_lock(root):
    # CLI mutations are Linux-only; offline unit tests call workflows with an injected runner.
    import fcntl
    directory = Path(root) / STATE
    directory = directory.parent
    if directory.is_symlink():
        raise ValueError("refusing a symlink initialization directory")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(directory, 0o700)
    lock_path = directory / "lock"
    if lock_path.is_symlink():
        raise ValueError("refusing a symlink initialization lock")
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("another board initialization is running") from None
        yield


def verify_runtime(root, run=command):
    root = Path(root)
    _, _, _, changed = plan(root)
    arguments = (root / "proc/cmdline").read_text("utf-8").split()
    console_args = [a for a in arguments if a.startswith(("console=", "earlycon", "earlyprintk"))]
    active = (root / "sys/class/tty/console/active").read_text("utf-8").split()
    services = {name: service_status(name, run) for name in GETTYS}
    owners = uart_owners(run)
    hardware = uart_runtime(root)
    checks = {
        "boot_environment_configured": not changed,
        "kernel_console_released": not any(a.startswith(("console=ttyS0", "earlycon", "earlyprintk"))
                                           for a in console_args),
        "active_console_released": "ttyS0" not in active,
        "getty_masked_and_stopped": all(s["UnitFileState"] == "masked"
                                         and s["ActiveState"] in ("inactive", "failed")
                                         and s["MainPID"] == "0" for s in services.values()),
        "uart_device_exists": (root / "dev/ttyS0").exists(),
        "uart_unoccupied": not owners,
        **hardware["checks"],
    }
    return {"checks": checks, "ready_for_servo": all(checks.values()), "console_arguments": console_args,
            "active_consoles": active, "getty": services, "uart_owner_pids": owners,
            "boot_id": boot_id(root), "bootloader_uart_output_disabled": False,
            "uart_hardware": hardware,
            "scope": "Linux UART console, pinmux and clock preparation; not servo communication or motion acceptance"}


def uart_runtime(root):
    """Read metadata only; never open UART or enable its clock for verification."""
    root = Path(root)
    tree = root / "sys/firmware/devicetree/base"
    if not tree.is_dir():
        tree = root / "proc/device-tree"
    checks = {"uart_pin_groups_configured": False, "uart_pinmux_applied": False,
              "uart_driver_clock_requested": False,
              "uart_clock_configured": False}
    details = {"checks": checks, "expected_pins": ["PB9", "PB10"],
               "expected_clock_hz": 48000000, "shared_clock_uarts": list(range(7))}
    try:
        def prop(node, name):
            return (node / name).read_bytes()

        def strings(node, name):
            return prop(node, name).rstrip(b"\0").decode().split("\0")

        def symbol(name):
            path = (tree / "__symbols__" / name).read_bytes().rstrip(b"\0").decode()
            resolved = (tree / path.lstrip("/")).resolve()
            if not resolved.is_relative_to(tree.resolve()):
                raise ValueError("device-tree symbol escapes tree")
            return resolved

        uart, active, sleep = (symbol(n) for n in ("uart0", "uart0_pins_active", "uart0_pins_sleep"))
        uart1 = symbol("uart1")
        checks["uart_driver_clock_requested"] = all(
            prop(node, "clock-frequency") == (48000000).to_bytes(4, "big") for node in (uart, uart1))
        details["active_pins"] = strings(active, "pins")
        details["sleep_pins"] = strings(sleep, "pins")
        checks["uart_pin_groups_configured"] = (
            details["active_pins"] == ["PB9", "PB10"]
            and details["sleep_pins"] == ["PB9", "PB10"]
            and strings(active, "function") == ["uart0"]
            and strings(sleep, "function") == ["gpio_in"]
            and strings(uart, "status") == ["okay"]
            and strings(uart, "pinctrl-names") == ["default", "sleep"]
            and prop(uart, "pinctrl-0") == prop(active, "phandle")
            and prop(uart, "pinctrl-1") == prop(sleep, "phandle"))
        mux = (root / "sys/kernel/debug/pinctrl/2000000.pinctrl/pinmux-pins").read_text()
        checks["uart_pinmux_applied"] = all(re.search(
            r"\(" + pin + r"\):[^\n]*device 2500000\.uart function uart0\b", mux)
            for pin in ("PB9", "PB10"))
        clocks = (root / "sys/kernel/debug/clk/clk_summary").read_text()
        rates = {}
        for line in clocks.splitlines():
            cells = line.split()
            if len(cells) >= 5 and cells[0] in ("uart0", "apb-uart"):
                rates[cells[0]] = int(cells[4])
        details["clock_rates"] = rates
        # UART0 may be gated while idle: rate, not enable count, matters.
        checks["uart_clock_configured"] = rates == {"uart0": 48000000, "apb-uart": 48000000}
    except (OSError, ValueError, UnicodeError) as exc:
        details["error"] = str(exc)
    return details


def compile_uart_overlay(root, run=command):
    """Compile and offline-apply against the installed base DTB before system writes."""
    base = Path(root) / "boot/dtb/allwinner/sun60i-a733-orangepi-zero3w.dtb"
    if not base.is_file():
        raise ValueError("installed base DTB missing: " + str(base))
    ccu_path = "/soc@3000000/ccu@2002000"
    properties = checked(["fdtget", "-p", str(base), ccu_path], run).split()
    if any(p.startswith("assigned-clock") for p in properties):
        raise ValueError("base CCU already has assigned clocks; preserve existing assignments for review")
    with tempfile.TemporaryDirectory(prefix="zelux-uart-check-") as tmp:
        source, artifact, merged = (Path(tmp) / n for n in ("uart.dts", "uart.dtbo", "merged.dtb"))
        atomic_bytes(source, UART_DTS.encode(), 0o600)
        checked(["dtc", "-@", "-I", "dts", "-O", "dtb", "-o", str(artifact), str(source)], run)
        checked(["fdtoverlay", "-i", str(base), "-o", str(merged), str(artifact)], run)
        for node, name, expected in (
            ("/soc@3000000/pinctrl@2000000/uart0_pins@0", "pins", "PB9 PB10"),
            ("/soc@3000000/pinctrl@2000000/uart0_pins@1", "pins", "PB9 PB10"),
            ("/soc@3000000/uart@2500000", "status", "okay"),
            ("/soc@3000000/pinctrl@2000000/uart0_pins@0", "function", "uart0"),
            ("/soc@3000000/pinctrl@2000000/uart0_pins@1", "function", "gpio_in"),
        ):
            actual = checked(["fdtget", "-t", "s", str(merged), node, name], run).strip()
            if actual != expected:
                raise ValueError("offline UART overlay verification failed: " + name)
        # Numeric clock IDs must never be used against another vendor CCU binding.
        ccu = checked(["fdtget", "-t", "s", str(merged), "/soc@3000000/ccu@2002000",
                       "compatible"], run).strip()
        if ccu != "allwinner,sun60iw2-ccu":
            raise ValueError("unverified UART clock provider: " + ccu)
        ccu_phandle = checked(["fdtget", "-t", "x", str(merged), "/soc@3000000/ccu@2002000",
                               "phandle"], run).strip()
        for name, expected in (("assigned-clocks", [int(ccu_phandle, 16), 46]),
                               ("assigned-clock-parents", [int(ccu_phandle, 16), 5]),
                               ("assigned-clock-rates", [48000000])):
            actual = checked(["fdtget", "-t", "x", str(merged), ccu_path, name], run)
            if [int(v, 16) for v in actual.split()] != expected:
                raise ValueError("offline UART clock verification failed: " + name)
        for node in ("/soc@3000000/uart@2500000", "/soc@3000000/uart@2501000"):
            value = checked(["fdtget", "-t", "u", str(merged), node, "clock-frequency"], run).strip()
            if value != "48000000":
                raise ValueError("offline UART driver clock request verification failed: " + node)
        return artifact.read_bytes()


def record_verification(root, run=command):
    state = load_state(root)
    if state is None:
        raise ValueError("no initialization transaction to verify")
    try:
        report = verify_runtime(root, run)
        state.update(status="verified" if report["ready_for_servo"] else "verification_failed",
                     verification=report)
        state.pop("error", None)
    except (OSError, ValueError) as exc:
        state.update(status="verification_failed", error=str(exc),
                     verification={"ready_for_servo": False, "error": str(exc)})
        save_state(root, state)
        raise
    save_state(root, state)
    return state


def managed_outputs(root):
    """Inspect every target before changing any system file; never overwrite foreign units."""
    root = Path(root)
    outputs = [(root / PROGRAM, Path(__file__).read_bytes().replace(b"\r\n", b"\n"), b"ZELUX_BOARD_INIT_TOOL_V1", 0o755),
               (root / "etc/systemd/system" / VERIFY_UNIT, SERVICE_TEXT.encode(),
                b"# Managed by ZELUX board-init v1", 0o644)]
    for path, _, marker, _ in outputs:
        if path.is_symlink() or (path.exists() and (not path.is_file() or marker not in path.read_bytes())):
            raise ValueError("refusing to replace unmanaged initialization file: " + str(path))
    for name in GETTYS:
        path = root / "etc/systemd/system" / name
        if path.is_symlink():
            if os.readlink(path) != "/dev/null":
                raise ValueError("custom getty override requires review: " + name)
        elif path.exists():
            raise ValueError("custom getty override requires review: " + name)
    return outputs


def prepare_system(root, power_disconnected, run=command):
    if not power_disconnected:
        raise ValueError("confirm servo power is disconnected with --servo-power-disconnected")
    root = Path(root)
    path, original, rendered, changed = plan(root)
    if not (root / "dev/ttyS0").exists():
        raise ValueError("/dev/ttyS0 is missing")
    initial_boot = boot_id(root)
    robot = service_status("robotd.service", run)
    if robot["ActiveState"] not in ("inactive", "failed") or robot["MainPID"] != "0":
        raise ValueError("robotd must already be stopped; initialization will not stop it")
    services = {name: service_status(name, run) for name in GETTYS}
    allowed = {int(s["MainPID"]) for s in services.values() if s["MainPID"].isdecimal() and s["MainPID"] != "0"}
    if set(uart_owners(run)) - allowed:
        raise ValueError("UART has owners other than getty; will not kill processes")
    artifact = root / UART_ARTIFACT
    if artifact.is_symlink() or artifact.parent.is_symlink():
        raise ValueError("refusing a symlink UART overlay target")
    overlay = compile_uart_overlay(root, run)
    if artifact.exists() and artifact.read_bytes() != overlay:
        raise ValueError("refusing to overwrite a different UART overlay; preserve it for review: " + str(artifact))
    initial_verification = verify_runtime(root, run)
    outputs = managed_outputs(root)
    state = load_state(root)
    current_hash = hashlib.sha256(original).hexdigest()
    if state and state["status"] != "verified" and current_hash not in (
            state.get("original_env_sha256"), state.get("desired_env_sha256")):
        raise ValueError("boot environment changed during an unfinished transaction; preserve backups and inspect")
    # Upgrade our own failed r1 transaction, preserving its backup before creating r2 state.
    if state and state.get("uart_overlay") == LEGACY_UART_OVERLAY:
        previous_state = state
        state = None
    else:
        previous_state = None
    directory = root / STATE
    if directory.parent.is_symlink():
        raise ValueError("refusing a symlink initialization directory")
    if state is None or state["status"] == "verified":
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup_dir = directory.parent / "backups" / stamp
        backup_dir.mkdir(parents=True, mode=0o700)
        atomic_bytes(backup_dir / "armbianEnv.txt", original)
        for target, _, _, _ in outputs:
            if target.exists():
                atomic_bytes(backup_dir / target.name, target.read_bytes())
        if state:
            atomic_bytes(backup_dir / "previous-state.json", json.dumps(state).encode())
        elif previous_state:
            atomic_bytes(backup_dir / "previous-state.json", json.dumps(previous_state).encode())
        state = {"schema": "zelux.board-initialization/v1", "board": "orangepi-zero3w",
                 "status": "preparing", "initial_boot_id": initial_boot,
                 "initial_verification": initial_verification,
                 "backup": str(backup_dir / "armbianEnv.txt"), "getty_before": services,
                 "original_env_sha256": current_hash,
                 "desired_env_sha256": hashlib.sha256(rendered).hexdigest()}
    state.update(status="preparing", phase="backup_saved", servo_power_disconnected_confirmed=True,
                 desired_env_sha256=hashlib.sha256(rendered).hexdigest(),
                 uart_overlay=UART_OVERLAY, uart_overlay_sha256=hashlib.sha256(overlay).hexdigest())
    state.setdefault("uart_overlay_existed", artifact.exists())
    save_state(root, state)
    try:
        for target, data, _, mode in outputs:
            if not target.exists() or target.read_bytes() != data:
                atomic_bytes(target, data, mode)
        checked(["systemctl", "daemon-reload"], run)
        checked(["systemctl", "enable", VERIFY_UNIT], run)
        state["phase"] = "boot_verifier_registered"
        save_state(root, state)
        # Durable artifact BEFORE enabling its name. Existing PWM overlays remain untouched.
        if not artifact.exists():
            atomic_bytes(artifact, overlay, 0o644)
        state["phase"] = "uart_overlay_installed"
        save_state(root, state)
        # The transaction backup is durable before this independent atomic boot edit.
        env_backup = apply_env(path, original, rendered)
        if env_backup:
            state["boot_env_backup"] = env_backup
        state["phase"] = "boot_environment_written"
        save_state(root, state)
        for name in GETTYS:
            checked(["systemctl", "mask", "--now", name], run)
            status = service_status(name, run)
            if (status["UnitFileState"] != "masked" or status["ActiveState"] not in ("inactive", "failed")
                    or status["MainPID"] != "0"):
                raise ValueError("getty mask/stop was not confirmed: " + name)
        report = verify_runtime(root, run)
        # Live DT pinmux/clock cannot change before reboot; never hot-apply them.
        non_boot_failures = [key for key, okay in report["checks"].items()
                             if not okay and key not in ("kernel_console_released", "active_console_released",
                                                        "uart_pin_groups_configured", "uart_pinmux_applied",
                                                        "uart_driver_clock_requested",
                                                        "uart_clock_configured")]
        if non_boot_failures:
            raise ValueError("preparation verification failed: " + ", ".join(non_boot_failures))
        state.update(status="verified" if report["ready_for_servo"] else "pending_reboot",
                     phase="preparation_complete", verification=report, changed_keys=changed)
        state.pop("error", None)
        save_state(root, state)
        return state
    except (OSError, ValueError) as exc:
        state.update(status="failed", error=str(exc))
        save_state(root, state)
        raise ValueError(str(exc) + "; no reboot requested; backups/state: " + str(directory)) from None


def request_reboot(root, state, run=command):
    if state.get("status") != "pending_reboot":
        return False
    robot = service_status("robotd.service", run)
    if robot["ActiveState"] not in ("inactive", "failed") or robot["MainPID"] != "0" or uart_owners(run):
        raise ValueError("robotd/UART became active after preparation; refusing reboot")
    state["reboot_requested"] = True
    save_state(root, state)
    try:
        checked(["systemctl", "--no-block", "reboot"], run)
    except (OSError, ValueError) as exc:
        state.update(reboot_requested=False, error="reboot request failed: " + str(exc))
        save_state(root, state)
        raise
    return True


def verified_boot_script(command, image):
    """Require the installed legacy U-Boot script to match the text we inspect."""
    if len(image) < 72:
        return False
    header = bytearray(image[:64])
    magic, header_crc, _, size, _, _, data_crc = struct.unpack(
        ">7I", header[:28])
    header[4:8] = b"\0" * 4
    payload = image[64:]
    return (magic == 0x27051956 and image[30] == 6 and image[31] == 0
            and len(payload) == size and zlib.crc32(header) == header_crc
            and zlib.crc32(payload) == data_crc and payload[4:8] == b"\0" * 4
            and int.from_bytes(payload[:4], "big") == len(command)
            and payload[8:] == command)


def plan(root):
    root = Path(root)
    tree = root / "proc/device-tree"
    if not tree.is_dir():
        tree = root / "sys/firmware/devicetree/base"
    ids = (tree / "compatible").read_bytes().split(b"\0")
    if b"xunlong,orangepi-zero3w" not in ids:
        raise ValueError("not an Orange Pi Zero 3W")
    if (root / "boot/extlinux/extlinux.conf").exists():
        raise ValueError("extlinux boot is not supported by this preparation tool")
    boot = root / "boot"
    env_path = boot / "armbianEnv.txt"
    if env_path.is_symlink() or not env_path.is_file():
        raise ValueError("require a regular /boot/armbianEnv.txt")
    command = (boot / "boot.cmd").read_bytes()
    if not verified_boot_script(command, (boot / "boot.scr").read_bytes()):
        raise ValueError("boot.scr does not match boot.cmd; refusing to guess the boot path")
    script = command.decode("utf-8")
    required = ('armbianEnv.txt', 'env import -t', 'user_overlays', 'overlay-user', 'fdt apply',
                '"${console}" = "display"',
                '"${console}" = "serial"', 'console=ttyS0,115200',
                '"${earlycon}" = "on"', 'earlyprintk=sunxi-uart,0x02500000')
    if not all(item in script for item in required):
        raise ValueError("unrecognized sun60iw2 console boot script; manual review required")
    original = env_path.read_bytes()
    content = original.decode("utf-8")
    lines = content.splitlines(keepends=True)
    values = {}
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if separator:
            key = key.strip()
            if key in values:
                raise ValueError("duplicate boot environment key: " + key)
            values[key] = value.strip()
    if values.get("overlay_prefix") != "sun60i-a733" or values.get("fdtfile") != (
            "allwinner/sun60i-a733-orangepi-zero3w.dtb"):
        raise ValueError("unverified DTB/overlay prefix")
    for key in ("extraargs", "extraboardargs"):
        if re.search(r"console=ttyS0|earlycon|earlyprintk", values.get(key, "")):
            raise ValueError(key + " contains serial/early console overrides; review manually")
    raw_overlays = values.get("user_overlays", "").partition("#")
    # New artifact name avoids overwriting the deployed r1 file. Keep r1 for rollback.
    overlays = [name for name in raw_overlays[0].split() if name != LEGACY_UART_OVERLAY]
    if UART_OVERLAY not in overlays:
        overlays.append(UART_OVERLAY)
    overlay_value = " ".join(overlays)
    if raw_overlays[1]:
        overlay_value += " #" + raw_overlays[2]
    replacements = {"console": "display", "earlycon": "off", "user_overlays": overlay_value}
    changed = []
    rendered = []
    for line in lines:
        key = line.partition("=")[0].strip()
        if not line.lstrip().startswith("#") and key in replacements:
            rendered.append(key + "=" + replacements[key] + "\n")
            if values[key] != replacements[key]:
                changed.append(key)
        else:
            rendered.append(line)
    for key, value in replacements.items():
        if key not in values:
            if rendered and not rendered[-1].endswith("\n"):
                rendered[-1] += "\n"
            rendered.append(key + "=" + value + "\n")
            changed.append(key)
    return env_path, original, "".join(rendered).encode("utf-8"), changed


def apply_env(path, original, rendered):
    if path.is_symlink() or path.read_bytes() != original:
        raise ValueError("boot environment changed since preview; retry")
    if original == rendered:
        return None
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = path.with_name(path.name + ".zelux-uart0-" + stamp + ".bak")
    with backup.open("xb") as stream:
        stream.write(original)
        stream.flush()
        os.fsync(stream.fileno())
    shutil.copystat(path, backup)
    fd, temporary = tempfile.mkstemp(prefix=".zelux-uart0-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(rendered)
            stream.flush()
            os.fsync(stream.fileno())
        shutil.copystat(path, temporary)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return str(backup)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/"), help="offline rootfs for preview/tests")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--apply", action="store_true", help="prepare UART pinmux/clock, console, getty and boot verification")
    modes.add_argument("--verify", action="store_true", help="check the running system without controlling motors")
    modes.add_argument("--status", action="store_true", help="show saved initialization result")
    parser.add_argument("--record", action="store_true", help="save --verify result (used by the boot unit)")
    parser.add_argument("--servo-power-disconnected", action="store_true", help="confirm physical servo power is disconnected")
    parser.add_argument("--reboot", action="store_true", help="request reboot only after successful preparation, if needed")
    args = parser.parse_args()
    if args.reboot and not args.apply:
        parser.error("--reboot requires --apply")
    if args.record and not args.verify:
        parser.error("--record requires --verify")
    if args.servo_power_disconnected and not args.apply:
        parser.error("--servo-power-disconnected requires --apply")
    try:
        if args.status:
            print(json.dumps(load_state(args.root) or {"status": "not_prepared"}, ensure_ascii=False, indent=2))
            return 0
        if args.apply or args.verify:
            if os.name != "posix" or args.root.resolve() != Path("/").resolve():
                raise ValueError("system initialization/verification requires the live Linux root; --root is preview-only")
            if os.geteuid() != 0:
                raise ValueError("use sudo for system initialization/verification")
        if args.apply:
            if not args.servo_power_disconnected:
                raise ValueError("confirm servo power is disconnected with --servo-power-disconnected")
            plan(args.root)  # Reject unknown boards/boot chains before even creating workflow state.
            with workflow_lock(args.root):
                state = prepare_system(args.root, True)
                print(json.dumps(state, ensure_ascii=False, indent=2), flush=True)
                if args.reboot:
                    request_reboot(args.root, state)
            return 0
        if args.verify:
            if args.record:
                with workflow_lock(args.root):
                    state = record_verification(args.root)
                result = state["verification"]
            else:
                result = verify_runtime(args.root)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["ready_for_servo"] else 1
        path, original, rendered, changed = plan(args.root)
        print(json.dumps({"schema": "zelux.uart-console-preparation/v1",
                          "mode": "preview", "changed_keys": changed,
                          "desired": {"console": "display", "earlycon": "off", "uart_overlay": UART_OVERLAY,
                                      "pins": ["PB9", "PB10"], "shared_uart_clock_hz": 48000000},
                          "backup": None, "ready_for_servo": False,
                          "next": "--apply --servo-power-disconnected [--reboot]",
                          "automatic_steps": ["offline compile/apply UART overlay (requires device-tree-compiler)",
                                              "backup configuration and getty state", "mask and stop UART0 gettys",
                                              "register post-boot verification", "record readiness without motor commands"],
                          "bootloader_uart_output_disabled": False}, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
