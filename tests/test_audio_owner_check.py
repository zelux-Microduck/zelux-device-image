import asyncio
from contextlib import asynccontextmanager
import importlib.util
from pathlib import Path
import os
import struct
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("audio_check", ROOT / "tools/check-audio-owner.py")
audio_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audio_check)


class KernelOwnership(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "Linux /proc fd symlinks")
    def test_finds_inherited_pcm_descriptors(self):
        with tempfile.TemporaryDirectory() as temporary:
            proc = Path(temporary)
            for pid in ("200", "201"):
                fds = proc / pid / "fd"
                fds.mkdir(parents=True)
                (fds / "5").symlink_to("/dev/snd/pcmC4D0c")
            card = proc / "asound/card4"
            with self.assertRaisesRegex(RuntimeError, "201"):
                audio_check.pcm_fds(proc, card, 200)
            (proc / "201/fd/5").unlink()
            self.assertEqual(audio_check.pcm_fds(proc, card, 200)["holders"], {"pcmC4D0c": [200]})

    def test_resolves_thread_owner_and_detects_unexpected_process(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            card = proc / "asound/card2"
            pcm = card / "pcm0c/sub0"
            pcm.mkdir(parents=True)
            (card / "id").write_text("aic3104\n")
            (pcm / "status").write_text("state: RUNNING\nowner_pid   : 385\n")
            (proc / "385").mkdir()
            (proc / "385/status").write_text("Name:\tpython3\nTgid:\t320\n")
            self.assertEqual(audio_check.card_directory(proc, "aic3104"), card)
            owners = audio_check.kernel_owners(proc, card)
            self.assertEqual(owners["pcm0c/sub0"]["pid"], 320)
            audio_check.require_owner(owners, 320, capture=True, play=False)
            with self.assertRaises(RuntimeError):
                audio_check.require_owner(owners, 321, capture=True, play=False)
            with self.assertRaises(RuntimeError):
                audio_check.require_owner(owners, 320, capture=True, play=True)
            (pcm / "status").write_text("closed\n")
            self.assertEqual(audio_check.kernel_owners(proc, card)["pcm0c/sub0"], {"state": "closed"})


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_never_opens_a_stream(self):
        owners = {"pcm0c/sub0": {"state": "closed"}}
        result = await audio_check.check("/does-not-exist", 3, lambda: owners)
        self.assertEqual(result, {"main_pid": 3, "before": owners})

    async def test_two_readers_adc_aggregates_and_ack_after_tone(self):
        opened = set()
        output = bytearray()
        format_info = {"rate": 16000, "channels": 1, "format": "s16le"}
        streams = []

        class Writer:
            def write(self, data):
                output.extend(data)

            async def drain(self):
                pass

        @asynccontextmanager
        async def fixture(path, **header):
            reader = asyncio.StreamReader()
            writer = Writer()
            item = (header["op"], id(reader))
            opened.add(item)
            try:
                if header["op"] == "capture":
                    reader.feed_data(struct.pack("<h", -101) * 32000)
                    streams.append(reader)
                    yield reader, writer, dict(format_info)
                elif header["op"] == "levels":
                    self.assertEqual(sum(op == "capture" for op, _ in opened), 2)
                    yield reader, writer, {"rate": 48000, "channels": 2, "format": "s16le",
                                           "frames": 48000, "tracks": [{"rms": 11}, {"rms": 22}]}
                else:
                    reader.feed_data(b'{"ok":true}\n')
                    yield reader, writer, {"id": "job"}
            finally:
                opened.remove(item)

        def observe():
            return {name: {"pid": 3} for name, op in (("pcm0c/sub0", "capture"), ("pcm0p/sub0", "play"))
                    if any(kind == op for kind, _ in opened)}

        with patch.object(audio_check, "request", fixture):
            result = await audio_check.check("", 3, observe, capture=True, play=True)
        self.assertFalse(opened)
        self.assertTrue(result["playback"]["drained"])
        self.assertEqual(result["adc"]["channels"], 2)
        self.assertEqual(result["subscription_1"]["frames"], 32000)
        self.assertEqual(result["subscription_2"]["peak"], 101)
        self.assertEqual(result["subscription_1"]["rms"], 101)
        self.assertEqual(struct.unpack(">I", output[:4]), (640,))
        self.assertEqual(output[-4:], bytes(4))
        self.assertEqual(len(output), 100 * (640 + 4) + 4)
