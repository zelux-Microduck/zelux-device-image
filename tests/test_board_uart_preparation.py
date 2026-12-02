"""Console preparation is explicit, backed up and never activates hardware."""
import importlib.util
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("uart_preparation", ROOT / "tools/prepare-orangepi-uart.py")
uart = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uart)

# A small boot-script fixture, not a production boot script.
COMMAND = b'''load armbianEnv.txt
env import -t ${load_addr} ${filesize}
if test "${console}" = "display"; then setenv consoleargs "console=tty1"; fi
if test "${console}" = "serial"; then setenv consoleargs "console=ttyS0,115200"; fi
if test "${earlycon}" = "on"; then setenv consoleargs "earlyprintk=sunxi-uart,0x02500000"; fi
# fixture user overlay boot path
for overlay in ${user_overlays}; do load overlay-user/${overlay}.dtbo; fdt apply ${load_addr}; done
'''
ENV = ('overlay_prefix=sun60i-a733\nfdtfile=allwinner/sun60i-a733-orangepi-zero3w.dtb\n'
       '# retain calibration-independent boot settings\nrootdev=UUID=test\n'
       'user_overlays=existing\nprivate=do-not-print\n')


def image(command):
    payload = struct.pack(">II", len(command), 0) + command
    header = bytearray(struct.pack(">7I4B32s", 0x27051956, 0, 0, len(payload),
                                   0, 0, zlib.crc32(payload), 5, 22, 6, 0, b"fixture"))
    header[4:8] = zlib.crc32(header).to_bytes(4, "big")
    return bytes(header) + payload


class UartPreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        tree = self.root / "proc/device-tree"
        tree.mkdir(parents=True)
        (tree / "compatible").write_bytes(b"xunlong,orangepi-zero3w\0arm,sun60iw2p1\0")
        self.boot = self.root / "boot"
        self.boot.mkdir()
        (self.boot / "boot.cmd").write_bytes(COMMAND)
        (self.boot / "boot.scr").write_bytes(image(COMMAND))
        self.env = self.boot / "armbianEnv.txt"
        self.env.write_text(ENV, encoding="utf-8", newline="\n")

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file()}

    def test_preview_is_read_only_and_preserves_unrelated_settings(self):
        before = self.snapshot()
        _, original, rendered, keys = uart.plan(self.root)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(original, ENV.encode())
        expected = ENV.replace('user_overlays=existing', 'user_overlays=existing ' + uart.UART_OVERLAY)
        self.assertEqual(rendered, (expected + 'console=display\nearlycon=off\n').encode())
        self.assertEqual(keys, ["user_overlays", "console", "earlycon"])

    def test_apply_creates_exact_backup_and_is_idempotent(self):
        self.env.write_text(ENV + "console=both\nearlycon=on\n", encoding="utf-8", newline="\n")
        before = self.snapshot()
        path, original, rendered, _ = uart.plan(self.root)
        backup = uart.apply_env(path, original, rendered)
        self.assertEqual(Path(backup).read_bytes(), original)
        self.assertEqual(self.env.read_bytes(), rendered)
        for name, content in before.items():
            if name != "boot/armbianEnv.txt":
                self.assertEqual((self.root / name).read_bytes(), content)
        path, original, rendered, keys = uart.plan(self.root)
        self.assertEqual(keys, [])
        self.assertIsNone(uart.apply_env(path, original, rendered))

    def test_rejects_changed_environment_since_plan(self):
        path, original, rendered, _ = uart.plan(self.root)
        self.env.write_text(ENV + "verbosity=7\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed since"):
            uart.apply_env(path, original, rendered)
        self.assertEqual(list(self.boot.glob("*.bak")), [])

    def test_rejects_corrupt_or_mismatching_boot_script(self):
        for candidate in (b"broken", image(COMMAND + b"# changed"), image(COMMAND)[:-1],
                          image(COMMAND)[:4] + b"\0\0\0\0" + image(COMMAND)[8:]):
            (self.boot / "boot.scr").write_bytes(candidate)
            before = self.snapshot()
            with self.assertRaisesRegex(ValueError, "does not match"):
                uart.plan(self.root)
            self.assertEqual(before, self.snapshot())

    def test_rejects_overrides_duplicates_unknown_dtb_and_board(self):
        for suffix in ("extraargs=console=ttyS0,115200\n", "extraboardargs=earlycon\n",
                       "console=both\nconsole=display\n", "overlay_prefix=other\n"):
            self.env.write_text(ENV + suffix, encoding="utf-8")
            before = self.snapshot()
            with self.assertRaises(ValueError):
                uart.plan(self.root)
            self.assertEqual(before, self.snapshot())
        self.env.write_text(ENV.replace("sun60i-a733-orangepi-zero3w.dtb", "other.dtb"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unverified"):
            uart.plan(self.root)
        (self.root / "proc/device-tree/compatible").write_bytes(b"radxa,zero3\0")
        with self.assertRaisesRegex(ValueError, "not an Orange"):
            uart.plan(self.root)

    def test_rejects_unknown_boot_semantics_and_extlinux(self):
        unknown = COMMAND.replace(b'"${earlycon}" = "on"', b'"${earlycon}" = "yes"')
        (self.boot / "boot.cmd").write_bytes(unknown)
        (self.boot / "boot.scr").write_bytes(image(unknown))
        with self.assertRaisesRegex(ValueError, "unrecognized"):
            uart.plan(self.root)
        (self.boot / "extlinux").mkdir()
        (self.boot / "extlinux/extlinux.conf").write_text("LABEL linux")
        with self.assertRaisesRegex(ValueError, "extlinux"):
            uart.plan(self.root)
