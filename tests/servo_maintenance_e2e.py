"""Release regression for the packaged Linux robotd, Agent and servo driver.

Place the release's Python packages on PYTHONPATH and run this file with
`--robotd /path/to/robotd`. The daemon opens the private PTY allocated here.
The driver opens only the test socket. Calibration journals and daemon runtime
identity live in a new temporary directory for every invocation.
"""
import argparse
import asyncio
import collections
import json
import logging
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from types import SimpleNamespace

PING = 0x01
READ = 0x02
WRITE = 0x03
CALIBRATE = 0x0B
SYNC_READ = 0x82
SYNC_WRITE = 0x83
BROADCAST = 0xFE
IDS = tuple(range(10, 15)) + tuple(range(20, 25)) + tuple(range(30, 35))
TEST_IDS = (20, 21)
SINGLE, EXTENDED = TEST_IDS
INITIAL = {SINGLE: 2123, EXTENDED: 6092}


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def packet(sid, code, data=b""):
    body = bytes([sid, len(data) + 2, code]) + bytes(data)
    return b"\xff\xff" + body + bytes([~sum(body) & 255])


def unsigned(regs, address):
    return struct.unpack_from("<H", regs, address)[0]


def set_word(regs, address, value):
    struct.pack_into("<H", regs, address, value)


def signed(word, signbit):
    return -(word & (signbit - 1)) if word & signbit else word


def encode(value, signbit):
    return signbit | -value if value < 0 else value


def decode_offset(word):
    """HD1910 register 31 uses bit 15 for sign and bits 0–10 for magnitude."""
    check((word & ~0x87ff) == 0, f"reserved register-31 bits set: {word:#06x}")
    magnitude = word & 0x07ff
    return -magnitude if word & 0x8000 else magnitude


def encode_offset(value):
    check(abs(value) <= 0x07ff, f"offset magnitude exceeds register 31: {value}")
    return abs(value) | (0x8000 if value < 0 else 0)


class ServoBank:
    """Independent model of an STS bus. Input coordinates change only on injection or a register write."""

    def __init__(self):
        import pty
        import tty
        self.master, self.slave = pty.openpty()
        tty.setraw(self.slave)
        self.port = os.ttyname(self.slave)
        check(self.port.startswith("/dev/pts/"), "expected private Linux PTY")
        self.registers = {}
        for sid in IDS:
            r = bytearray(256)
            r[:5] = bytes([3, 46, 0, 10, 31])
            r[5] = sid
            r[8] = 1    # acknowledge unicast writes
            r[18] = 52  # full-angle position feedback enabled
            r[33] = 4   # single-turn position control
            r[55] = 1   # EEPROM locked
            r[62] = 82  # 8.2 V
            r[63] = 30  # 30 degrees C
            set_word(r, 11, 4095)
            set_word(r, 56, 2048)
            self.registers[sid] = r
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.count = collections.Counter()
        self.writes = []
        self.error = None
        self.worker = threading.Thread(target=self.serve, daemon=True)
        self.worker.start()

    def feedback(self, sid, value):
        with self.lock:
            set_word(self.registers[sid], 56, encode(value, 0x8000))

    def write(self, sid, address, data):
        r = self.registers[sid]
        if address == 31:
            check(r[55] == 0 and len(data) == 2, "offset written with wrong width or locked EEPROM")
            before = decode_offset(unsigned(r, 31))
            after = decode_offset(int.from_bytes(data, "little"))
            pos = signed(unsigned(r, 56), 0x8000)
            set_word(r, 56, encode(pos + before - after, 0x8000))
        r[address:address + len(data)] = data
        if address in (31, 55):
            self.writes.append((sid, address, list(data)))

    def respond(self, sid, op, p):
        self.count[op] += 1
        if sid == BROADCAST:
            if op == SYNC_READ:
                addr, width, *ids = p
                return b"".join(packet(i, 0, self.registers[i][addr:addr + width]) for i in ids if i in self.registers)
            if op == SYNC_WRITE:
                addr, width = p[:2]
                for ix in range(2, len(p), width + 1):
                    self.write(p[ix], addr, p[ix + 1:ix + 1 + width])
                return b""
            raise RuntimeError(f"unexpected broadcast instruction {op:#x}")
        if sid not in self.registers:
            return b""
        r = self.registers[sid]
        if op == PING:
            return packet(sid, 0)
        if op == READ:
            addr, width = p
            return packet(sid, 0, r[addr:addr + width])
        if op == WRITE:
            self.write(sid, p[0], p[1:])
            return packet(sid, 0)
        if op == CALIBRATE:
            check(p == b"\x00\x08" and not r[55] and r[40] == 0, "invalid calibration frame/torque/lock")
            old = decode_offset(unsigned(r, 31))
            pos = signed(unsigned(r, 56), 0x8000)
            expected = (old + pos) % 4096 - 2048
            check(abs(expected) <= 2047, "unrepresentable half-turn")
            set_word(r, 31, encode_offset(expected))
            set_word(r, 56, 2048)
            self.writes.append((sid, "native-center", list(p)))
            return packet(sid, 0)
        raise RuntimeError(f"unhandled instruction {op:#x} on {sid}")

    def serve(self):
        buf = bytearray()
        try:
            while not self.stop.is_set():
                if not select.select([self.master], [], [], 0.1)[0]:
                    continue
                buf.extend(os.read(self.master, 4096))
                while len(buf) >= 4:
                    check(buf[:2] == b"\xff\xff", f"invalid wire header {buf[:8].hex()}")
                    size = buf[3] + 4
                    if len(buf) < size:
                        break
                    frame = bytes(buf[:size])
                    del buf[:size]
                    check((sum(frame[2:]) & 255) == 255, f"bad checksum: {frame.hex()}")
                    with self.lock:
                        reply = self.respond(frame[2], frame[4], frame[5:-1])
                    while reply:
                        reply = reply[os.write(self.master, reply):]
        except Exception as exc:
            self.error = exc

    def close(self):
        self.stop.set()
        self.worker.join(2)
        os.close(self.master)
        os.close(self.slave)


async def take_ready(module, bank, proc):
    deadline = time.monotonic() + 30
    while True:
        check(proc.poll() is None, f"robotd exited ({proc.returncode})")
        check(bank.error is None, f"PTY emulator failed: {bank.error}")
        try:
            return await module.cmd("bus", {"op": "take", "supported": True})
        except Exception as exc:
            if time.monotonic() >= deadline:
                raise RuntimeError(f"servo bus never became available: {exc}; PTY frames {bank.count}") from exc
            await asyncio.sleep(0.2)


async def exercise(folder, bank, proc):
    from zelux_drivers.radxa.servo import RadxaServo
    from zeluxd.hal.radxa import RadxaHal
    from zeluxd.modules.servos import Module

    hub = SimpleNamespace(modules={}, posture="holding", log_line=lambda *a, **kw: None)
    config = SimpleNamespace(state_dir=folder, mode="linux", servo_port=bank.port, servo_baud=1_000_000)
    ctx = SimpleNamespace(config=config, state={}, hub=hub)
    # Instantiate only the servo binding; all production RadxaHal forwarding methods remain intact.
    ctx.hal = object.__new__(RadxaHal)
    driver = ctx.hal.servo = RadxaServo(ctx)
    check(not driver.sim, "driver must communicate with a real robotd socket")
    module = Module(ctx)
    taken = await take_ready(module, bank, proc)
    try:
        check(taken["online"] == len(IDS), f"incomplete take: {taken}")
        profile = await ctx.hal.center_profile()
        joint_ids = {r["id"] for r in profile["joints"]}
        check(profile["profile_id"] == "feetech-hd1910" and profile["layout_id"] == "microduck-15",
              f"unexpected profile: {profile}")
        check(profile["target"] == 2048 and joint_ids == set(IDS), f"unexpected topology: {profile}")
        # Force-off using the public maintenance command if the daemon's startup policy held any joints.
        if any(r[40] for r in bank.registers.values()):
            await module.cmd("torque", {"on": False, "ids": list(IDS)})
        for sid, value in INITIAL.items():
            bank.feedback(sid, value)
        writes_before = len(bank.writes)
        plan = await module.cmd("center_plan", {"ids": list(TEST_IDS)})
        check(len(bank.writes) == writes_before, "preview must not write")
        expected_offsets = {sid: value % 4096 - 2048 for sid, value in INITIAL.items()}
        rows = {row["id"]: row for row in plan["rows"]}
        check(plan["plan_id"] and rows.keys() == expected_offsets.keys(), "incomplete center plan")
        for sid, before in INITIAL.items():
            row = rows[sid]
            check(row["raw_pos"] == before and row["planned_offset"] == expected_offsets[sid]
                  and row["offset"] == 0 and not row["torque"], f"bad preview row: {row}")
        # A whole-turn change cannot be accepted even when the folded single-turn angle is identical.
        bank.feedback(EXTENDED, INITIAL[EXTENDED] + 4096)
        try:
            await module.cmd("center", {"ids": list(TEST_IDS), "confirm": True, "plan_id": plan["plan_id"]})
        except Exception as exc:
            stale = str(exc)
        else:
            raise RuntimeError("a stale whole turn was admitted")
        check(len(bank.writes) == writes_before, "stale preflight wrote to the servo")
        check(not module.center_backup_path.exists(), "stale preflight created a backup")
        bank.feedback(EXTENDED, INITIAL[EXTENDED])
        plan = await module.cmd("center_plan", {"ids": list(TEST_IDS)})
        # Regular register 31 calibrates the approved target; +1 count of sensor jitter is acceptable.
        bank.feedback(SINGLE, INITIAL[SINGLE] + 1)
        result = await module.cmd("center", {"ids": list(TEST_IDS), "confirm": True, "plan_id": plan["plan_id"]})
        check(result["centered"] == list(TEST_IDS), f"center result: {result}")
        attained = {}
        for sid in TEST_IDS:
            row = await driver.servo_read(sid)
            check(abs(row["pos"] - 2048) <= 2 and row["offset"] == expected_offsets[sid] and not row["torque"],
                  f"bad center readback: {row}")
            attained[sid] = (row["pos"], row["offset"])
        check(bank.count[CALIBRATE] == 1, "extended position must use native calibration")
        check(any(entry[:2] == (SINGLE, 31) for entry in bank.writes), "missing single-turn offset write")
        restored = await module.cmd("center_undo", {"confirm": True})
        for sid in TEST_IDS:
            row = await driver.servo_read(sid)
            check(row["offset"] == 0 and not row["torque"], f"undo readback: {row}")
            check(bank.registers[sid][55] == 1, f"unlocked EEPROM after undo: {sid}")
            original_position = INITIAL[sid] + (1 if sid == SINGLE else 0)
            check(row["pos"] % 4096 == original_position % 4096, f"physical pose changed: {row}")
        archive = Path(restored["backup_archive"])
        check(archive.is_file() and not module.center_backup_path.exists(), "undo must archive the active journal")
        check(set(restored["restored"]) == set(TEST_IDS) and len(restored["restored"]) == len(TEST_IDS),
              f"incomplete undo: {restored}")
        return {
            "PASS": True, "transport": "Agent / RadxaHal / RadxaServo / robot.servoSession / robotd / Linux PTY",
            "take": taken["online"], "preview_offsets": expected_offsets, "jitter": 1,
            "center_readback": attained, "undo": restored["restored"], "stale_turn": stale,
            "write_trace": bank.writes[writes_before:],
        }
    finally:
        await module.cmd("bus", {"op": "release"})


def stop_daemon(proc):
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def run(binary, folder):
    runtime = folder / "run"
    runtime.mkdir(mode=0o700)
    state = folder / "state"
    state.mkdir(mode=0o700)
    sock = runtime / "robotd.sock"
    os.environ["ZELUX_ROBOTD_SOCKET"] = str(sock)
    os.environ["ZELUX_SERVO_SIM"] = "0"
    with ExitStack() as stack:
        bank = ServoBank()
        stack.callback(bank.close)
        cfg = folder / "params.toml"
        cfg.write_text(f"""[bus]
port = "{bank.port}"
protocol = "feetech-sts"
[bus.imu]
source = "unavailable"
[policy]
enabled = false
[safety]
battery_empty_shutdown = false
[audio]
enabled = false
greet = false
pet_detect = false
[theremin]
enabled = false
[chorale]
accept = false
[duck_detector]
enabled = false
[head_imu]
enabled = false
""", encoding="utf-8")
        env = {**os.environ, "DUCK_RUNTIME_DIR": str(runtime), "DUCK_IDENTITY": "servo-maintenance-e2e",
               "RUST_LOG": "info"}
        log = stack.enter_context((folder / "robotd.log").open("w+b"))
        proc = subprocess.Popen(
            [str(binary), "--socket", str(sock), "--params", str(cfg), "--port", bank.port, "--no-policy"],
            cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        )
        stack.callback(stop_daemon, proc)
        try:
            result = asyncio.run(exercise(state, bank, proc))
            check((runtime / "robotd" / "identity.json").is_file(), "missing isolated robotd runtime identity")
            return result
        except Exception:
            size = log.seek(0, os.SEEK_END)
            log.seek(max(0, size - 8000))
            print(log.read().decode(errors="replace"), file=sys.stderr)
            print(f"PTY counts: {bank.count}, error: {bank.error}", file=sys.stderr)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--robotd", type=Path, required=True)
    args = parser.parse_args()
    check(sys.platform.startswith("linux"), "Linux is required for the real serial backend and PTY")
    logging.basicConfig(level=logging.WARNING)
    binary = args.robotd.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="zelux-servo-") as tmp:
        result = run(binary, Path(tmp))
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
