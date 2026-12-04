#!/usr/bin/env python3
"""Build an isolated ISP602 runtime with the upstream A733 IMX219 profile.

No root required. No system libraries, boot settings or services are changed.
Vendor algorithm archives remain upstream; this tool downloads a pinned source
archive and records its provenance, it does not redistribute vendor binaries.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request


COMMIT = '516fd7443810e0807b289829dbae1ae5a62e0cb5'
URL = f'https://codeload.github.com/radxa/allwinner-isp6xx/tar.gz/{COMMIT}'
SHA256 = 'f02c6b51b3943566e4f7a1705c66fd8c08739c4588f7900ac933ec531aa50f0b'
ENTRY = '{"imx219", "imx219_1080p_isp_cfg", 1920, 1080, 30, 0, 0, &imx219_1080p_isp_cfg}'


def patch_profile(source):
    # Vendor VIN reports frame interval 1 despite 30 fps streaming. Exact-match
    # the 1080p calibration, rather than fuzzy-matching the 8MP profile.
    if source.count(ENTRY) != 1:
        raise ValueError('Expected exactly one upstream A733 IMX219 1080p profile')
    return source.replace(ENTRY, ENTRY.replace('1080, 30,', '1080, 1,'))


def build(output, source_archive=None):
    if platform.system() != 'Linux' or platform.machine() not in ('aarch64', 'arm64'):
        raise RuntimeError('Build on 64-bit ARM Linux; cross-build is not implemented')
    if not shutil.which('cc'):
        raise RuntimeError('A C compiler is required')
    if output.exists():
        raise FileExistsError('Use a new output directory; refusing to overwrite a runtime')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='zelux-imx219-build-') as directory:
        work = Path(directory)
        archive = work / 'source.tar.gz'
        print('Verifying pinned upstream ISP602 source', flush=True)
        digest = hashlib.sha256()
        source = source_archive.open('rb') if source_archive else urllib.request.urlopen(URL, timeout=90)
        with source as remote, archive.open('wb') as local:
            while block := remote.read(1024 * 1024):
                digest.update(block)
                local.write(block)
        if digest.hexdigest() != SHA256:
            raise RuntimeError('Upstream archive SHA256 mismatch')
        prefix = f'allwinner-isp6xx-{COMMIT}/'
        algorithm = 'isp6xx/libisp/out/isp602/glibc_64/libisp_algo.a'
        with tarfile.open(archive) as tar:
            members = [member for member in tar.getmembers()
                       if member.name.startswith(prefix + 'isp6xx/')
                       and ('/out/' not in member.name or member.name == prefix + algorithm)
                       and not any(part in member.name for part in ('/isp_ai_awb/', '/isp_vencode/'))]
            tar.extractall(work, members=members, filter='data')
        root = work / prefix / 'isp6xx'
        lib = root / 'libisp'
        parser = lib / 'isp_cfg/isp_ini_parse.c'
        parser.write_text(patch_profile(parser.read_text()), encoding='utf-8')
        objects = work / 'objects'
        objects.mkdir()
        result = work / 'runtime'
        result.mkdir()
        includes = ['-I' + str(lib / path) for path in
                    ('.', 'include', 'include/V4l2Camera', 'include/device', 'isp_dev', 'iniparser/src')]
        flags = ['-O2', '-fPIC', '-DISP_VERSION=602', '-D_GNU_SOURCE',
                 '-Wno-incompatible-pointer-types', *includes]
        def run(args):
            subprocess.run(args, cwd=lib, check=True)
        def compile(path):
            obj = objects / (path.replace('/', '_').replace('..', 'parent') + '.o')
            run(['cc', *flags, '-c', str(lib / path), '-o', str(obj)])
            return str(obj)
        print('Building IMX219 1080p tuning and ISP runtime', flush=True)
        common = [compile(path) for path in (
            'iniparser/src/iniparser.c', 'iniparser/src/dictionary.c', 'isp_cfg/isp_ini_parse.c')]
        rest = [compile(path) for path in (
            'isp.c', 'isp_events/events.c', 'isp_tuning/isp_tuning.c',
            'isp_manage/isp_manage.c', 'isp_manage/isp_helper.c',
            'isp_dev/media.c', 'isp_dev/isp_dev.c', 'isp_dev/video.c',
            'isp_dev/isp_v4l2_helper.c', 'isp_math/matrix.c', 'isp_math/isp_math_util.c')]
        run(['cc', '-shared', '-Wl,-soname,libisp_ini.so', '-o', str(result / 'libisp_ini.so'),
             *common, '-lm'])
        run(['cc', '-shared', '-Wl,-soname,libisp.so', '-o', str(result / 'libisp.so'),
             *rest, *common, str(root / 'libisp/out/isp602/glibc_64/libisp_algo.a'),
             '-lpthread', '-lrt', '-lm', '-ldl'])
        api = compile('../AWIspApi.c')
        run(['cc', '-shared', '-Wl,-soname,libAWIspApi.so', '-Wl,-rpath,$ORIGIN',
             '-o', str(result / 'libAWIspApi.so'), api, '-L' + str(result), '-lisp', '-lisp_ini'])
        manifest = {'schema': 'zelux.camera-isp-build/v1', 'source_url': URL,
                    'source_commit': COMMIT, 'archive_sha256': SHA256, 'isp_version': 602,
                    'profile': 'imx219_1080p_isp_cfg', 'lookup_frame_interval': 1,
                    'libraries': {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                  for path in result.glob('*.so')}}
        (result / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        shutil.copytree(result, output)
        print(json.dumps({'ok': True, 'output': str(output), 'manifest': manifest}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--source-archive', type=Path, help='Use a local archive; the pinned SHA256 is still required')
    parser.add_argument('--build', action='store_true', help='Download and build; otherwise preview only')
    args = parser.parse_args()
    if not args.build:
        print(json.dumps({'mode': 'preview', 'source_url': URL, 'sha256': SHA256,
                          'output': str(args.output), 'system_changes': False}, indent=2))
    else:
        build(args.output.resolve(), args.source_archive)


if __name__ == '__main__':
    main()
