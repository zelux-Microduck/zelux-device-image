import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    'imx219_isp_build', Path(__file__).parents[1] / 'tools/build-imx219-isp.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class Imx219IspTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)


    def test_profile_patch_changes_only_a733_1080p_frame_interval(self):
        other = '{"imx219", "imx219_3280_2464_isp_cfg", 3280, 2464, 30, 0, 0, &cfg}'
        result = builder.patch_profile(builder.ENTRY + '\n' + other)
        self.assertIn('1920, 1080, 1, 0, 0', result)
        self.assertIn(other, result)


    def test_profile_patch_rejects_missing_source(self):
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            builder.patch_profile('')


    def test_profile_patch_rejects_duplicate_source(self):
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            builder.patch_profile(builder.ENTRY + builder.ENTRY)

    def test_checksum_mismatch_does_not_produce_runtime(self):
        output = self.root / 'runtime'
        with patch.object(builder.platform, 'system', return_value='Linux'), \
             patch.object(builder.platform, 'machine', return_value='aarch64'), \
             patch.object(builder.shutil, 'which', return_value='/usr/bin/cc'), \
             patch.object(builder.urllib.request, 'urlopen', return_value=io.BytesIO(b'wrong source')):
            with self.assertRaisesRegex(RuntimeError, 'SHA256 mismatch'):
                builder.build(output)
        self.assertFalse(output.exists())

    def test_existing_runtime_is_not_overwritten(self):
        output = self.root / 'runtime'
        output.mkdir()
        with patch.object(builder.platform, 'system', return_value='Linux'), \
             patch.object(builder.platform, 'machine', return_value='aarch64'), \
             patch.object(builder.shutil, 'which', return_value='/usr/bin/cc'):
            with self.assertRaises(FileExistsError):
                builder.build(output)
