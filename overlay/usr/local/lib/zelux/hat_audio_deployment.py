"""Reconcile the device's applied HAT topology with the privileged audio installer."""
import json
import os
from pathlib import Path
import stat
import subprocess
import tomllib

import hardware_catalog as catalog


CONFIG = Path("/etc/zelux/zelux.toml")
PROFILES = Path("/usr/share/zelux")
STATUS = Path("/run/zelux-hat-audio/status.json")
OFFLINE = Path("/etc/zelux/d1-audio-offline")
D1 = "elec-rpi-robot-hat-d1"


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


def selected_board():
    try:
        stored = read_applied(topology_path())
    except FileNotFoundError:
        return None
    if not isinstance(stored, dict) or stored.get("board_id") != "orangepi-zero3w":
        return None
    hats = stored.get("hats")
    if not isinstance(hats, list) or len(hats) != 1 or not isinstance(hats[0], dict) or hats[0].get("profile_id") != D1:
        return None
    board = catalog.detect_board(PROFILES / "boards")
    if (board["id"] != "orangepi-zero3w" or board["state"] not in ("recognized", "acceptance_pending")
            or stored.get("board_fingerprint") != board["fingerprint"]):
        return None
    profiles = catalog.hat_catalog(PROFILES / "hats")
    if not any(profile["id"] == D1 and profile.get("speaker") for profile in profiles):
        return None
    topology = {key: stored.get(key) for key in ("schema", "hats", "bindings")}
    catalog.resolve_topology(board, profiles, topology)
    return board["fingerprint"]


class SelectionChanged(Exception):
    pass


def reconcile(deploy, write):
    try:
        fingerprint = selected_board()
    except (OSError, ValueError, TypeError, KeyError):
        STATUS.unlink(missing_ok=True)
        raise
    if fingerprint is None:
        STATUS.unlink(missing_ok=True)
        return

    def publish(state, detail):
        data = {"state": state, "board_fingerprint": fingerprint, "detail": detail}
        write(STATUS, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def require_current():
        if selected_board() != fingerprint:
            raise SelectionChanged()

    publish("preparing", "正在准备 D1 扬声器")
    try:
        reboot = deploy(require_current, OFFLINE.exists())
        require_current()
    except SelectionChanged:
        STATUS.unlink(missing_ok=True)
        return
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as exc:
        publish("error", str(exc)[:512])
        raise
    if reboot:
        publish("reboot_required", "驱动已准备好，重启主控后可试音")
    else:
        publish("ready", "D1 扬声器已就绪")
