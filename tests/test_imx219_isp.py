import importlib.util
import io
from pathlib import Path
from unittest.mock import patch

import pytest


spec = importlib.util.spec_from_file_location(
    'imx219_isp_build', Path(__file__).parents[1] / 'tools/build-imx219-isp.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def test_profile_patch_changes_only_a733_1080p_frame_interval():
    other = '{"imx219", "imx219_3280_2464_isp_cfg", 3280, 2464, 30, 0, 0, &cfg}'
    result = builder.patch_profile(builder.ENTRY + '\n' + other)
    assert '1920, 1080, 1, 0, 0' in result
    assert other in result


@pytest.mark.parametrize('source', ['', builder.ENTRY + builder.ENTRY])
def test_profile_patch_fails_closed_on_source_drift(source):
    with pytest.raises(ValueError, match='exactly one'):
        builder.patch_profile(source)


def test_checksum_mismatch_does_not_produce_runtime(tmp_path):
    output = tmp_path / 'runtime'
    with patch.object(builder.platform, 'system', return_value='Linux'), \
         patch.object(builder.platform, 'machine', return_value='aarch64'), \
         patch.object(builder.shutil, 'which', return_value='/usr/bin/cc'), \
         patch.object(builder.urllib.request, 'urlopen', return_value=io.BytesIO(b'wrong source')):
        with pytest.raises(RuntimeError, match='SHA256 mismatch'):
            builder.build(output)
    assert not output.exists()


def test_existing_runtime_is_not_overwritten(tmp_path):
    output = tmp_path / 'runtime'
    output.mkdir()
    with patch.object(builder.platform, 'system', return_value='Linux'), \
         patch.object(builder.platform, 'machine', return_value='aarch64'), \
         patch.object(builder.shutil, 'which', return_value='/usr/bin/cc'):
        with pytest.raises(FileExistsError):
            builder.build(output)
