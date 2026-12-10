#!/usr/bin/env python3
"""Inspect kernel PCM ownership; optionally exercise zeluxd's existing local audio socket."""
import argparse
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, suppress
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
from array import array


def main_pid():
    value = subprocess.check_output(
        ["systemctl", "show", "--property=MainPID", "--value", "zeluxd.service"],
        text=True, timeout=5,
    ).strip()
    if not value.isdecimal() or int(value) < 1:
        raise RuntimeError("zeluxd.service 未运行")
    return int(value)


def card_directory(proc, card):
    for directory in sorted((proc / "asound").glob("card[0-9]*")):
        if directory.name[4:] == card or (directory / "id").read_text().strip() == card:
            return directory
    raise RuntimeError(f"未找到 ALSA 声卡 {card}")


def kernel_owners(proc, directory):
    """ALSA reports the opening thread ID. Compare its thread-group ID with MainPID."""
    result = {}
    for status in sorted(directory.glob("pcm[0-9]*[cp]/sub[0-9]*/status")):
        pcm = status.parent.parent.name
        name = pcm + "/" + status.parent.name
        data = status.read_text()
        if data.strip() == "closed":
            result[name] = {"state": "closed"}
            continue
        owner = re.search(r"^owner_pid\s*:\s*(\d+)", data, re.MULTILINE)
        if not owner:
            raise RuntimeError(f"内核未报告 {name} 的 owner_pid，无法核实独占状态")
        tid = int(owner[1])
        task = (proc / str(tid) / "status").read_text()
        tgid = re.search(r"^Tgid:\s*(\d+)", task, re.MULTILINE)
        if not tgid:
            raise RuntimeError(f"无法解析线程 {tid} 的进程 ID")
        state = re.search(r"^state\s*:\s*(\S+)", data, re.MULTILINE)
        result[name] = {"tid": tid, "pid": int(tgid[1]), "state": state[1] if state else "open"}
    if not result:
        raise RuntimeError(f"{directory.name} 无可检查的 PCM 子流")
    return result


def require_owner(result, pid, *, capture, play):
    opened = {name: row["pid"] for name, row in result.items() if "pid" in row}
    others = {name: other for name, other in opened.items() if other != pid}
    if others:
        raise RuntimeError(f"声卡子流存在其他持有者 {others}，zeluxd MainPID 为 {pid}")
    for required, suffix in ((capture, "c"), (play, "p")):
        if required and not any(name.split("/")[0].endswith(suffix) for name in opened):
            raise RuntimeError(f"已请求音频，但 zeluxd 未持有声卡的 {suffix} 子流")


def pcm_fds(proc, directory, pid):
    # Unlike owner_pid, this also finds an open PCM fd inherited by a child.
    card = directory.name[4:]
    pattern = re.compile(rf"/dev/snd/(pcmC{card}D\d+[cp])(?: \(deleted\))?")
    holders = {}
    hidden = set()
    for process in proc.iterdir():
        if not process.name.isdecimal():
            continue
        current = int(process.name)
        try:
            for fd in (process / "fd").iterdir():
                try:
                    match = pattern.fullmatch(os.readlink(fd))
                except (FileNotFoundError, ProcessLookupError):
                    continue
                if match:
                    holders.setdefault(match[1], set()).add(current)
        except PermissionError:
            hidden.add(current)
        except (FileNotFoundError, ProcessLookupError):
            continue
    other = sorted({owner for owners in holders.values() for owner in owners if owner != pid})
    if other:
        raise RuntimeError(f"发现 zeluxd 之外的进程持有声卡文件描述符 {other}")
    return {"holders": {dev: sorted(owners) for dev, owners in holders.items()},
            "inaccessible_processes": len(hidden), "visibility": "partial" if hidden else "full"}


async def reply(reader):
    line = await reader.readline()
    if not line:
        raise EOFError("zeluxd 提前关闭了音频连接")
    response = json.loads(line)
    if not response.get("ok"):
        raise RuntimeError(response.get("error") or response.get("code") or "音频请求失败")
    return response


@asynccontextmanager
async def request(path, **header):
    reader, writer = await asyncio.open_unix_connection(path)
    try:
        writer.write(json.dumps({"v": 1, **header}).encode() + b"\n")
        await writer.drain()
        yield reader, writer, await reply(reader)
    finally:
        writer.close()
        with suppress(OSError):
            await writer.wait_closed()


async def capture_levels(reader, header):
    if (header["rate"], header["channels"], header["format"]) != (16000, 1, "s16le"):
        raise ValueError(f"录音格式与约定不符 {header}")
    peak = squares = frames = 0
    for _ in range(100):
        values = array("h")
        values.frombytes(await reader.readexactly(640))
        if sys.byteorder != "little":
            values.byteswap()
        peak = max(peak, abs(min(values)), abs(max(values)))
        squares += sum(v * v for v in values)
        frames += len(values)
    return {"rate": 16000, "channels": 1, "format": "s16le", "frames": frames,
            "rms": round(math.sqrt(squares / frames), 2), "peak": peak}


async def play_tone(reader, writer):
    # 440 Hz, two seconds, 5% digital peak (-26 dBFS) with a 20 ms fade at both ends.
    rate, length = 16000, 32000
    for start in range(0, length, 320):
        block = bytearray()
        for i in range(start, start + 320):
            fade = min(1, i / 320, (length - 1 - i) / 320)
            sample = round(1638 * fade * math.sin(2 * math.pi * 440 * i / rate))
            block.extend(struct.pack("<h", sample))
        writer.write(struct.pack(">I", len(block)) + block)
    writer.write(bytes(4))
    await writer.drain()
    await reply(reader)
    return {"rate": rate, "channels": 1, "format": "s16le", "frames": length, "drained": True}


async def adc_levels(path):
    async with request(path, op="levels") as (_, __, levels):
        tracks = levels.get("tracks", [])
        if not (len(tracks) == levels["channels"] and levels["frames"] >= levels["rate"]
                and levels["format"] == "s16le"):
            raise ValueError("ADC 电平返回的帧数或声道信息不完整")
        return levels


async def check(path, pid, observe, *, capture=False, play=False, inspect_fds=None):
    report = {"main_pid": pid, "before": observe()}
    require_owner(report["before"], pid, capture=False, play=False)
    if not (capture or play):
        if inspect_fds:
            report["pcm_fds"] = inspect_fds()
        return report
    async with AsyncExitStack() as stack:
        captures = []
        if capture:
            for _ in range(2):
                reader, _, header = await stack.enter_async_context(request(path, op="capture"))
                captures.append((reader, header))
        if play:
            player, writer, _ = await stack.enter_async_context(
                request(path, op="play", rate=16000, channels=1, format="s16le", kind="effect")
            )
        report["active"] = observe()
        require_owner(report["active"], pid, capture=capture, play=play)
        if inspect_fds:
            report["pcm_fds"] = inspect_fds()
        checks = {f"subscription_{index+1}": capture_levels(reader, header)
                  for index, (reader, header) in enumerate(captures)}
        if capture:
            checks["adc"] = adc_levels(path)
        if play:
            checks["playback"] = play_tone(player, writer)
        values = await asyncio.gather(*checks.values())
        report.update(zip(checks, values))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true", help="订阅两路共享的语音流，并检查原始 ADC 各轨电平")
    parser.add_argument("--play", action="store_true", help="通过 zeluxd 播放两秒 440 Hz 低幅测试音")
    parser.add_argument("--card", default="aic3104", help="ALSA 声卡 ID 或编号（默认 aic3104）")
    parser.add_argument("--socket", default=os.environ.get("ZELUX_AUDIO_SOCKET", "/run/zelux-audio/audio.sock"))
    args = parser.parse_args()
    try:
        pid = main_pid()
        proc = Path("/proc")
        directory = card_directory(proc, args.card)

        async def run():
            return await asyncio.wait_for(
                check(args.socket, pid, lambda: kernel_owners(proc, directory),
                      capture=args.capture, play=args.play,
                      inspect_fds=lambda: pcm_fds(proc, directory, pid)), 12)

        result = asyncio.run(run())
        result.update(ok=True, card=directory.name)
    except (OSError, EOFError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError,
            asyncio.TimeoutError) as exc:
        result = {"ok": False, "error": str(exc) or "音频验收超时"}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
