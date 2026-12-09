"""Reconcile the device's applied HAT topology with the privileged audio installer."""
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys
import tempfile
import tomllib

if __name__ == "__main__":
    # The systemd unit runs Python in isolated mode.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import hardware_catalog as catalog


CONFIG = Path("/etc/zelux/zelux.toml")
PROFILES = Path("/usr/share/zelux")
STATUS = Path("/run/zelux-hat-audio/status.json")
# Privileged code and offline policy are installed by the image. The catalog
# selects a recipe ID, never an executable or an argument supplied by the Agent.
RECIPES = {
    "orangepi-d1-aic3104": (Path("/usr/share/zelux/d1-audio/tools/install-orangepi-audio.py"),
                            Path("/etc/zelux/d1-audio-offline")),
}


def topology_path():
    try:
        with CONFIG.open("rb") as config:
            system = tomllib.load(config).get("system", {})
    except FileNotFoundError:
        system = {}
    # zeluxd-run sets ZELUX_STATE from this setting; relative paths are relative
    # to zeluxd.service's WorkingDirectory. The request file carries no input.
    state = Path(system.get("state_dir", "/var/lib/zelux"))
    return Path("/opt/zelux/current/software") / state / "hardware-topology.json"


def read_applied(path):
    # Agent atomically replaces this file. Never follow a link or block on a FIFO.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise ValueError("Invalid applied HAT topology file")
        data = stream.read(65537)
        if len(data) > 65536:
            raise ValueError("Applied HAT topology too large")
        return json.loads(data)


def selected_route():
    try:
        stored = read_applied(topology_path())
    except FileNotFoundError:
        return None
    board = catalog.detect_board(PROFILES / "boards")
    profiles = catalog.hat_catalog(PROFILES / "hats")
    return catalog.resolve_applied_speaker(board, profiles, stored)


class SelectionChanged(Exception):
    pass


def prepare_route(deployment_id, require_current):
    recipe = RECIPES.get(deployment_id)
    if recipe is None:
        raise ValueError(f"未安装扬声器部署方案：{deployment_id}")
    program, offline = recipe
    return runpy.run_path(str(program))["prepare_applied"](require_current, offline.exists())


def publish(route, phase, detail):
    record = {key: route[key] for key in ("board_fingerprint", "route_fingerprint", "driver_id", "deployment_id")}
    record.update(state=phase, detail=detail)
    fd, name = tempfile.mkstemp(dir=STATUS.parent, prefix=".status-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream, ensure_ascii=False)
        os.chmod(name, 0o644)
        os.replace(name, STATUS)
    finally:
        Path(name).unlink(missing_ok=True)


def reconcile():
    while True:
        try:
            route = selected_route()
        except (OSError, ValueError, TypeError, KeyError):
            STATUS.unlink(missing_ok=True)
            raise
        if not route or route["deployment_id"] is None:
            STATUS.unlink(missing_ok=True)
            return

        def require_current():
            try:
                current = selected_route()
            except (OSError, ValueError, TypeError, KeyError) as exc:
                raise SelectionChanged() from exc
            if current != route:
                raise SelectionChanged()

        publish(route, "preparing", "正在准备 HAT 扬声器")
        try:
            try:
                reboot = prepare_route(route["deployment_id"], require_current)
            except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as exc:
                require_current()
                publish(route, "error", str(exc)[:512])
                raise
            require_current()
        except SelectionChanged:
            # Reconcile the new mount even if systemd coalesced its notification
            # while the previous installer was building.
            continue
        if reboot:
            publish(route, "reboot_required", "驱动已准备好，重启主控后可试音")
        else:
            publish(route, "ready", "HAT 扬声器已就绪")
        return


def main():
    import fcntl

    os.environ["LC_ALL"] = "C"
    os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", ""), "/usr/sbin", "/sbin"])
    with STATUS.with_name("lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        reconcile()


if __name__ == "__main__":
    main()
