#!/usr/bin/env python3
"""Install the Orange Pi Zero 3W D1 codec and initialize its J1 mixer on first boot."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time


RELEASE = "6.6.98-vendor-sun60iw2"
OVERLAY = "sun60i-a733-d1-aic3104"
KERNEL = Path("/lib/modules") / RELEASE
MODDIR = KERNEL / "updates/zelux-d1-audio"
MODULES = ("snd-soc-tlv320aic3x.ko", "snd-soc-tlv320aic3x-i2c.ko")
DTBO = Path("/boot/overlay-user") / (OVERLAY + ".dtbo")
ENV = Path("/boot/armbianEnv.txt")
CARD = Path("/proc/asound/aic3104/pcm0p")
STATE = Path("/var/lib/zelux-d1-audio")
PROGRAM = Path("/usr/local/sbin/zelux-d1-audio")
UNIT = Path("/etc/systemd/system/zelux-d1-audio.service")
WANTS = UNIT.parent / "multi-user.target.wants" / UNIT.name
PREPARE = Path(__file__).resolve().with_name("prepare-orangepi-audio.py")
DTS = PREPARE.parent.parent / "device-tree/overlays" / (OVERLAY + ".dts")
# Shipped before the installer recorded its DTS revision (b704748, dtc 1.7.2).
LEGACY_DTBO_SHA = "8b9638b0ae08e58ba3aff3500a6752f62fe3ff9dad44455268534d60c6056329"
DUPLEX_DTBO_SHA = "c9f373003a5a50123cae4630992cab543d4ea15d7513bf643f1adbaadee46724"
IMAGE_PACKAGE = "linux-image-vendor-sun60iw2"
UNIT_TEXT = """[Unit]
Description=Initialize D1 J1 speaker mixer
After=alsa-restore.service alsa-state.service
Before=zeluxd.service
ConditionPathExists=/var/lib/zelux-d1-audio/installed.json
ConditionPathExists=!/var/lib/zelux-d1-audio/mixer.done

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /usr/local/sbin/zelux-d1-audio --initialize-mixer
TimeoutStartSec=60

[Install]
WantedBy=multi-user.target
"""


def run(*args):
    subprocess.run(args, check=True)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def atomic_write(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".d1-audio-", delete=False) as stream:
        staged = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.chmod(staged, mode)
            stream.close()
            os.replace(staged, path)
            if os.name == "posix":
                directory = os.open(path.parent, os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        finally:
            stream.close()
            staged.unlink(missing_ok=True)


def overlay_env(data, enable):
    """Edit only the D1 token, retaining other settings, comments and line endings."""
    token = OVERLAY.encode()
    rows = data.splitlines(keepends=True)
    indices = [i for i, row in enumerate(rows) if row.startswith(b"user_overlays=")]
    if len(indices) > 1:
        raise ValueError("Multiple user_overlays definitions in armbianEnv.txt")
    if not indices:
        if not enable:
            return data
        end = b"\r\n" if b"\r\n" in data else b"\n"
        return data + (end if data and not data.endswith(b"\n") else b"") + b"user_overlays=" + token + end
    i = indices[0]
    row = rows[i].removeprefix(b"user_overlays=")
    value, comment, tail = row.rstrip(b"\r\n").partition(b"#")
    present = token in value.split()
    if present == enable:
        return data
    if enable:
        original = value.rstrip()
        value = original + (b" " if original else b"") + token + value[len(original):]
        if comment and not value.endswith((b" ", b"\t")):
            value += b" "
    else:
        value = re.sub(rb"(?<!\S)" + re.escape(token) + rb"(?!\S)", b"", value)
    rows[i] = b"user_overlays=" + value + comment + tail + row[len(row.rstrip(b"\r\n")):]
    return b"".join(rows)


def check_board():
    dt = Path("/proc/device-tree/compatible")
    if (platform.release() != RELEASE or platform.machine() != "aarch64"
            or not dt.is_file() or b"xunlong,orangepi-zero3w" not in dt.read_bytes().split(b"\0")):
        raise ValueError(f"D1 audio requires an Orange Pi Zero 3W running arm64 {RELEASE}")
    if ENV.is_symlink() or not ENV.is_file() or Path("/boot/extlinux/extlinux.conf").exists():
        raise ValueError("Expected Armbian boot using a regular /boot/armbianEnv.txt")
    data = ENV.read_bytes()
    for key, value in ((b"overlay_prefix", b"sun60i-a733"),
                       (b"fdtfile", b"allwinner/sun60i-a733-orangepi-zero3w.dtb")):
        entries = [line.split(b"=", 1)[1].split(b"#", 1)[0].strip() for line in data.splitlines()
                   if line.startswith(key + b"=")]
        if entries and entries != [value]:
            raise ValueError(f"Unexpected {key.decode()} in {ENV}")


def dependencies(build, dry_run, no_deps, *, overlay_only=False):
    commands = ({"device-tree-compiler": ("dtc",)} if overlay_only
                else {"alsa-utils": ("alsactl", "aplay", "amixer")})
    if build:
        commands.update({"build-essential": ("gcc", "make"), "kmod": ("modinfo", "modprobe", "depmod"),
                         "device-tree-compiler": ("dtc", "fdtget", "fdtoverlay")})
    packages = [pkg for pkg, names in commands.items() if not all(shutil.which(cmd) for cmd in names)]
    if build:
        headers = KERNEL / "build"
        kernel_release = headers / "include/config/kernel.release"
        if not (kernel_release.is_file() and kernel_release.read_text().strip() == RELEASE
                and (headers / "Module.symvers").is_file()):
            files = output("dpkg-query", "-L", IMAGE_PACKAGE).splitlines()
            if f"/boot/vmlinuz-{RELEASE}" not in files and f"/lib/modules/{RELEASE}" not in files:
                raise ValueError(f"Cannot match {IMAGE_PACKAGE} to {RELEASE}. Install matching headers first.")
            version = output("dpkg-query", "-W", "-f=${Version}", IMAGE_PACKAGE)
            packages.append(f"linux-headers-vendor-sun60iw2={version}")
    if not packages:
        return True
    print("D1 system packages required:", " ".join(packages), flush=True)
    if no_deps:
        raise ValueError("Install the listed packages on the board, or run with dependencies enabled.")
    if dry_run:
        return False
    args = ["--no-remove", "--no-install-recommends", "install", *packages]
    try:
        run("apt-get", "update")
        plan = output("apt-get", "-s", *args)
    except subprocess.CalledProcessError as error:
        raise ValueError(f"APT cannot resolve the D1 dependencies for {RELEASE}: {' '.join(packages)}. "
                         f"Check the configured package archive or preinstall these versions.") from error
    for name in re.findall(r"^Inst (linux-(?:image|dtb|headers)\S*)", plan, re.MULTILINE):
        if not any(p.startswith(name + "=") for p in packages):
            raise ValueError(f"Dependency resolution would change {name}. Check the running kernel packages.")
    try:
        run("apt-get", "-y", *args)
    except subprocess.CalledProcessError as error:
        raise ValueError(f"APT could not install the D1 dependencies for {RELEASE}: {' '.join(packages)}") from error
    return True


def digest(data):
    return hashlib.sha256(data).hexdigest()


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def set_env(before, after):
    if ENV.is_symlink() or ENV.read_bytes() != before:
        raise ValueError(f"{ENV} changed during preparation. Retry with the current boot settings.")
    if before != after:
        atomic_write(ENV, after, stat.S_IMODE(ENV.stat().st_mode))


def managed_paths():
    return [*(MODDIR / name for name in MODULES), DTBO, PROGRAM, UNIT]


def validate_files(record, partial=False):
    for path in managed_paths():
        if partial and not os.path.lexists(path):
            continue
        expected = {record["files"][path.name]}
        if path == DTBO and "overlay_update" in record:
            expected.add(record["overlay_update"]["target"])
        if path.is_symlink() or not path.is_file() or digest(path.read_bytes()) not in expected:
            raise ValueError(f"Managed file missing or modified: {path}. Restore it before retrying.")
    if os.path.lexists(WANTS):
        if not WANTS.is_symlink() or WANTS.resolve() != UNIT.resolve():
            raise ValueError(f"Unexpected systemd link: {WANTS}")
    elif not partial:
        raise ValueError(f"First-boot mixer service is disabled: {UNIT.name}")


def rollback(dry_run=False):
    journal = STATE / "installed.json"
    if not journal.is_file():
        print("No managed D1 audio installation to roll back.")
        return
    record = json.loads(journal.read_text())
    validate_files(record, partial=True)
    original = (STATE / "armbianEnv.txt").read_bytes()
    current = ENV.read_bytes()
    restored = original if current == overlay_env(original, True) else overlay_env(current, False)
    if dry_run:
        print("Would remove the D1 overlay and installer-owned modules and first-boot service.")
        return
    # Remove the boot reference before removing its target. Keep the journal until recovery completes.
    set_env(current, restored)
    WANTS.unlink(missing_ok=True)
    for path in managed_paths():
        path.unlink(missing_ok=True)
    run("depmod", "-a", RELEASE)
    run("systemctl", "daemon-reload")
    (STATE / "mixer.done").unlink(missing_ok=True)
    if CARD.is_dir():
        atomic_write(STATE / "rolled-back-boot", boot_id().encode(), 0o600)
    journal.unlink()
    print("D1 boot configuration rolled back. Reboot when ready to unload the codec.")


def install(candidate, before, after, guard=None):
    payload = {MODDIR / name: (candidate / name).read_bytes() for name in MODULES}
    payload.update({DTBO: (candidate / DTBO.name).read_bytes(), PROGRAM: Path(__file__).read_bytes(),
                    UNIT: UNIT_TEXT.encode()})
    for path in (*payload, WANTS):
        if os.path.lexists(path):
            raise ValueError(f"Existing unmanaged audio file: {path}")
    if ENV.read_bytes() != before:
        raise ValueError(f"Boot settings changed while building. Retry: {ENV}")
    if guard:
        guard()
    journal = STATE / "installed.json"
    record = {"phase": "preparing", "boot_id": boot_id(),
              "overlay_source": overlay_source(),
              "files": {path.name: digest(data) for path, data in payload.items()}}
    atomic_write(STATE / "armbianEnv.txt", before, 0o600)
    atomic_write(journal, json.dumps(record).encode(), 0o600)
    try:
        for path, data in payload.items():
            atomic_write(path, data)
        run("depmod", "-a", RELEASE)
        run("modprobe", "snd_soc_tlv320aic3x_i2c")
        run("systemctl", "daemon-reload")
        run("systemctl", "enable", UNIT.name)
        validate_files(record)
        if guard:
            guard()
        set_env(before, after)
        record["phase"] = "installed"
        atomic_write(journal, json.dumps(record).encode(), 0o600)
    except BaseException:
        rollback()
        raise


def mixer_value(name):
    text = output("amixer", "-c", "aic3104", "cget", "name=" + name)
    match = re.search(r"^\s*: values=([^\s]+)\s*$", text, re.MULTILINE)
    if not match:
        raise ValueError(f"Unexpected AIC3104 mixer readback for {name}")
    return match.group(1)


def configure_mixer():
    controls = (("Line Playback Switch", "off,off"), ("Left Line Mixer DACL1 Switch", "on"),
                ("Right Line Mixer DACR1 Switch", "on"), ("Line DAC Playback Volume", "118,118"),
                ("Line Playback Volume", "0,0"), ("PCM Playback Volume", "106,106"),
                ("Line Playback Switch", "on,on"))
    for name, value in controls:
        run("amixer", "-c", "aic3104", "-q", "cset", "name=" + name, value)
        if mixer_value(name) != value:
            raise ValueError(f"AIC3104 mixer did not accept {name}={value}")
    run("alsactl", "store", "aic3104")
    print("D1 J1 mixer initialized and saved.")


def initialize_mixer():
    done = STATE / "mixer.done"
    if done.exists():
        return
    if json.loads((STATE / "installed.json").read_text())["phase"] != "installed":
        raise ValueError("Audio installation interrupted; rerun --prepare-audio")
    for _ in range(30):
        if CARD.is_dir():
            configure_mixer()
            atomic_write(done, b"J1 mixer initialized\n", 0o600)
            return
        time.sleep(1)
    raise ValueError("aic3104 playback card did not appear. Check kernel logs and the D1 connection.")


def overlay_source():
    return digest(DTS.read_bytes().replace(b"\r\n", b"\n"))


def update_overlay(record, journal, dry_run, no_deps, guard):
    """Upgrade just the owned boot blob. The journal accepts both sides of its atomic rename."""
    source = overlay_source()
    pending = record.get("overlay_update")
    if not pending and record.get("overlay_source") == source:
        return
    previous = record["files"][DTBO.name]
    if previous not in (LEGACY_DTBO_SHA, DUPLEX_DTBO_SHA):
        raise ValueError(f"Unknown D1 overlay revision: {DTBO}. Preserved its contents.")
    if pending and pending["source"] != source:
        raise ValueError("An earlier D1 overlay update is incomplete. Retry with that package or roll back.")
    dependencies(False, dry_run, no_deps, overlay_only=True)
    if dry_run:
        print("Would upgrade only the managed D1 audio device-tree overlay; a reboot is required.")
        return True
    with tempfile.TemporaryDirectory(prefix="zelux-d1-overlay-") as tmp:
        candidate = Path(tmp) / DTBO.name
        run("dtc", "-@", "-I", "dts", "-O", "dtb", "-o", candidate, DTS)
        blob = candidate.read_bytes()
    target = digest(blob)
    if pending and pending["target"] != target:
        raise ValueError("D1 overlay candidate differs from the interrupted update.")
    if guard:
        guard()
    validate_files(record)
    current_env = ENV.read_bytes()
    if overlay_env(current_env, True) != current_env:
        raise ValueError("D1 overlay is no longer enabled; boot files were left untouched.")
    if digest(DTBO.read_bytes()) != target:
        pending = {"target": target, "source": source, "boot_id": boot_id()}
        record["overlay_update"] = pending
        atomic_write(journal, json.dumps(record).encode(), 0o600)
        atomic_write(DTBO, blob, stat.S_IMODE(DTBO.stat().st_mode))
    if pending:
        record["overlay_boot_id"] = pending["boot_id"]
    record.pop("overlay_update", None)
    record["overlay_source"] = source
    record["files"][DTBO.name] = target
    atomic_write(journal, json.dumps(record).encode(), 0o600)


def duplex_pins_loaded():
    tree = Path("/sys/firmware/devicetree/base")
    try:
        path = (tree / "__symbols__/i2s0_plat").read_bytes().rstrip(b"\0").decode()
        node = tree / path.lstrip("/")
        default = (node / "pinctrl-0").read_bytes()
        return len(default) == 16 and default == (node / "pinctrl-1").read_bytes()
    except FileNotFoundError:
        return False


def prepare(dry_run, no_deps, guard=None):
    before = ENV.read_bytes()
    after = overlay_env(before, True)
    journal = STATE / "installed.json"
    if journal.exists():
        record = json.loads(journal.read_text())
        if record["phase"] != "installed":
            if dry_run:
                print("Interrupted D1 installation. A normal run will recover and retry.")
                return False
            if before == after:
                # Power loss after committing the boot token but before the final journal write.
                validate_files(record)
                record["phase"] = "installed"
                atomic_write(journal, json.dumps(record).encode(), 0o600)
            else:
                rollback()
                return prepare(False, no_deps, guard)
        validate_files(record)
        if after != before:
            raise ValueError("Audio overlay was removed from armbianEnv.txt; use --rollback-audio before reinstalling.")
        if update_overlay(record, journal, dry_run, no_deps, guard):
            return True
        if record.get("overlay_boot_id") == boot_id():
            print("Updated D1 audio overlay is staged. Reboot the controller when ready.")
            return True
        if CARD.is_dir():
            if record.get("overlay_boot_id") and not duplex_pins_loaded():
                raise ValueError("D1 card is registered, but the updated I2S pins were not loaded at boot. "
                                 "Check the boot overlay and any later overlays.")
            if not dry_run and not (STATE / "mixer.done").exists():
                if guard:
                    guard()
                initialize_mixer()
            print("D1 playback card aic3104 is registered.")
            return False
        if record["boot_id"] != boot_id():
            raise ValueError("D1 card missing after reboot. Check journalctl -b -k and journalctl -u zelux-d1-audio.")
    elif CARD.is_dir():
        rolled_back = STATE / "rolled-back-boot"
        if rolled_back.is_file() and rolled_back.read_text() == boot_id() and before != after:
            raise ValueError("D1 rollback is pending. Reboot before preparing audio again.")
        if dependencies(False, dry_run, no_deps):
            # J1 uses the right line output. Studio mute and volume are independent of this route.
            right = mixer_value("Line DAC Playback Volume").split(",")[-1]
            if int(right) > 0 and mixer_value("Right Line Mixer DACR1 Switch") == "on":
                print("Existing D1 J1 route is configured. Preserved volume and mute.")
            elif dry_run:
                print("Existing D1 J1 route is inactive. Would initialize its mixer.")
            else:
                if guard:
                    guard()
                with tempfile.TemporaryDirectory(prefix="zelux-d1-mixer-") as tmp:
                    snapshot = Path(tmp) / "asound.state"
                    run("alsactl", "-f", snapshot, "store", "aic3104")
                    try:
                        configure_mixer()
                    except BaseException:
                        run("alsactl", "-f", snapshot, "restore", "aic3104")
                        raise
        return False
    else:
        if before == after:
            raise ValueError("An unmanaged D1 overlay is already configured. Check its files and boot status.")
        ready = dependencies(True, dry_run, no_deps)
        if dry_run:
            if ready:
                run(sys.executable, PREPARE, "--check")
            print("Would build the codec modules, install the first-boot mixer service and enable the D1 overlay.")
            return False
        with tempfile.TemporaryDirectory(prefix="zelux-d1-install-") as temp:
            candidate = Path(temp) / "candidate"
            run(sys.executable, PREPARE, "--output", candidate)
            install(candidate, before, after, guard)
    print("D1 audio prepared. Reboot the controller when ready, then use Studio's speaker test.")
    return True


@contextmanager
def installation_lock():
    import fcntl
    STATE.mkdir(mode=0o700, exist_ok=True)
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def prepare_applied(guard, no_deps):
    with installation_lock():
        guard()
        check_board()
        return prepare(False, no_deps, guard)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-deps", action="store_true")
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--initialize-mixer", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--ensure-deps", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--applied-hat", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--reboot", action="store_true")
    parser.add_argument("--servo-power-disconnected", action="store_true")
    args = parser.parse_args()
    if (args.reboot != args.servo_power_disconnected
            or args.reboot and (args.dry_run or args.rollback or args.initialize_mixer)):
        parser.error("--reboot and --servo-power-disconnected must be used together with --prepare-audio")
    if not args.dry_run and os.geteuid() != 0:
        parser.error("Use sudo to install or roll back D1 audio")
    os.environ["LC_ALL"] = "C"
    os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", ""), "/usr/sbin", "/sbin"])
    if args.applied_hat:
        if any(value for key, value in vars(args).items() if key != "applied_hat"):
            parser.error("--applied-hat runs only as the HAT deployment service")
        sys.path.insert(0, "/usr/local/lib/zelux")
        from hat_audio_deployment import main as prepare_mounted_audio
        return prepare_mounted_audio()
    check_board()
    if args.dry_run:
        return rollback(True) if args.rollback else prepare(True, args.no_deps)
    with installation_lock():
        if args.rollback:
            rollback()
        elif args.initialize_mixer:
            initialize_mixer()
        elif args.ensure_deps:
            if not (STATE / "installed.json").exists():
                dependencies(not CARD.is_dir(), False, args.no_deps)
        elif prepare(False, args.no_deps) and args.reboot:
            run("systemctl", "reboot")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"D1 audio setup failed: {error}")
