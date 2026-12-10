"""Audio upgrade isolation. All fixtures use a temporary root or fake systemd."""
import importlib.util
import hashlib
import runpy
import sys
import zipfile
from types import SimpleNamespace
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('prepare_robot_sounds', ROOT / 'tools/prepare-robot-sounds.py')
sounds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sounds)


class VoiceBankTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.bank = self.root / 'custom-bank'
        self.config = self.root / 'robotd.toml'
        self.config.write_text('[audio]\nbank = ' + json.dumps(self.bank.as_posix()) + '\n')
        self.receipt = self.root / 'receipt.json'

    @staticmethod
    def render(args, check):
        folder = Path(args[-1])
        (folder / 'chirp').mkdir(parents=True)
        (folder / 'chirp/test.wav').write_bytes(b'known generated wav')
        (folder / '.seed').write_text('42:5')

    def seed(self):
        with patch.object(sounds.subprocess, 'run', side_effect=self.render):
            sounds.prepare(self.config, Path('fake-sounds'), self.receipt)

    def test_custom_bank_skips_rendering_even_if_seed_is_old(self):
        self.bank.mkdir()
        (self.bank / '.seed').write_text('7:2')
        (self.bank / 'mine.wav').write_bytes(b'my recording')
        with patch.object(sounds.subprocess, 'run', side_effect=AssertionError):
            sounds.prepare(self.config, Path('fake-sounds'), self.receipt)
        self.assertFalse(self.receipt.exists())
        self.assertEqual((self.bank / 'mine.wav').read_bytes(), b'my recording')

    def test_new_bank_rolls_back_only_while_unchanged(self):
        self.seed()
        self.seed()
        sounds.rollback(self.receipt)
        self.assertFalse(self.bank.exists())
        self.seed()
        (self.bank / 'chirp/test.wav').write_bytes(b'operator edit')
        sounds.rollback(self.receipt)
        self.assertEqual((self.bank / 'chirp/test.wav').read_bytes(), b'operator edit')

    @unittest.skipUnless(hasattr(os, 'chown'), 'POSIX ownership')
    def test_empty_historical_directory_keeps_its_mode_and_survives_rollback(self):
        self.bank.mkdir(mode=0o750)
        self.seed()
        self.assertEqual(self.bank.stat().st_mode & 0o777, 0o750)
        sounds.rollback(self.receipt)
        self.assertEqual(list(self.bank.iterdir()), [])
        self.assertEqual(self.bank.stat().st_mode & 0o777, 0o750)

    def test_incomplete_render_never_replaces_existing_path(self):
        with patch.object(sounds.subprocess, 'run', return_value=None), self.assertRaises(ValueError):
            sounds.prepare(self.config, Path('fake-sounds'), self.receipt)
        self.assertFalse(self.bank.exists())
        self.assertFalse(self.receipt.exists())


class LegacyWakeTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'posix' and shutil.which('bash'), 'Linux bash')
    def test_ref_listener_runtime_enablement_and_active_state_round_trip(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / 'software/zeluxd').mkdir(parents=True)
            (root / 'software/zeluxd/host_audio.py').touch()
            script = (ROOT / 'install.sh').read_text()
            funcs = script[script.index('save_audio_unit()'):script.index('do_rollback()')]
            fake = """
set -eu
BACKUP=$1
SRC_SOFTWARE=$1/software
was_enabled=enabled-runtime
was_active=yes
die() { echo "$*" >&2; exit 1; }
systemctl() {
    case "$1" in
      is-enabled) if [[ ${2-} == --quiet ]]; then return 1; fi
                  if [[ $2 == zelux-wakeword.service ]]; then echo "$was_enabled"; else echo disabled; fi;;
      is-active) [[ $3 == zelux-wakeword.service && $was_active == yes ]];;
      show) echo /nonexistent;;
      disable) [[ $2 == --runtime && $3 == zelux-wakeword.service ]]; was_enabled=disabled;;
      stop) [[ $2 == zelux-wakeword.service ]]; was_active=no;;
      enable) [[ $2 == --runtime && $3 == zelux-wakeword.service ]]; was_enabled=enabled-runtime;;
      start) [[ $2 == zelux-wakeword.service ]]; was_active=yes;;
      *) exit 20;;
    esac
}
"""
            check = """
migrate_audio_units
[[ $was_enabled == disabled && $was_active == no ]]
restore_audio_unit zelux-wakeword.service "$BACKUP/zelux-wakeword.service.state"
[[ $was_enabled == enabled-runtime && $was_active == yes ]]
was_enabled=disabled
was_active=no
migrate_audio_units
restore_audio_unit zelux-wakeword.service "$BACKUP/zelux-wakeword.service.state"
[[ $was_enabled == disabled && $was_active == no ]]
"""
            subprocess.run(['bash', '-c', fake + funcs + check, 'test', str(root)], check=True)


    @unittest.skipUnless(os.name == 'posix' and shutil.which('bash'), 'Linux bash')
    def test_rollback_restores_files_before_starting_old_owners(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup = root / 'backup'
            active = root / 'active'
            backup.mkdir()
            active.symlink_to('new-release')
            saved = Path(str(backup) + str(active))
            saved.parent.mkdir(parents=True)
            saved.symlink_to('old-release')
            (backup / 'manifest.tsv').write_text('file\t' + str(active) + '\n')
            for unit, state in [('zeluxd', 'enabled yes'), ('zelux-wakeword', 'disabled yes'),
                                ('zelux-local-ai', 'disabled no')]:
                (backup / (unit + '.service.state')).write_text(state + '\n')
            source = (ROOT / 'install.sh').read_text()
            funcs = source[source.index('restore_audio_unit()'):source.index('# ---------------------------------------------------------------- 安装')]
            harness = """
set -eu
SCRIPT_DIR=$1
backup=$2
link=$3
agent=yes
wake=no
warn() { echo "$*" >&2; }
log() { :; }
path_allowed() { [[ $1 == "$link" ]]; }
systemctl() {
    case "$1" in
      is-active) [[ $3 == zeluxd.service && $agent == yes ]];;
      is-enabled) return 1;;
      daemon-reload|enable) :;;
      stop) [[ $2 == zeluxd.service ]]; agent=no;;
      start) [[ $(readlink "$link") == old-release ]]
             case "$2" in zeluxd.service) agent=yes;; zelux-wakeword.service) wake=yes;; *) exit 3;; esac;;
      *) exit 4;;
    esac
}
"""
            check = """
do_rollback "$backup"
[[ $agent == yes && $wake == yes && $(readlink "$link") == old-release ]]
"""
            subprocess.run(['bash', '-c', harness + funcs + check, 'test', str(ROOT),
                            str(backup), str(active)], check=True)

class BinaryPackagingTests(unittest.TestCase):
    def test_locked_ort_above_floor_and_incomplete_candidate_cleanup(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        self.addCleanup(sys.path.remove, str(ROOT / 'tools'))
        package = runpy.run_path(str(ROOT / 'tools/package-robotd-release.py'))['package']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source'
            for folder in ['pet-detect/models', 'duck-ipc-proto/src', 'robotd/systemd', 'zelux-audio-client']:
                (source / folder).mkdir(parents=True)
            (source / 'Cargo.toml').write_text('[workspace.metadata.onnxruntime]\nfloor="1.23"\ntarget="1.28.0"\n')
            (source / 'pet-detect/models/pet_detect.onnx').write_bytes(b'model')
            (source / 'duck-ipc-proto/src/lib.rs').write_text('pub const API_VERSION: u32 = 48;')
            (source / 'zelux-audio-client/Cargo.toml').write_text('[package]')
            unit = '[Service]\nExecStart=/opt/robot/daemon/current/bin/robotd\nGroup=robot\n'
            (source / 'robotd/systemd/robotd.service').write_text(unit)
            (source / 'LICENSE').write_text('robotd fixture')
            config = root / 'robotd.toml'
            config.write_text('[audio]\n')
            target = root / 'target'
            binaries = target / 'aarch64-unknown-linux-gnu/release'
            (binaries / 'examples').mkdir(parents=True)
            elf = b'\x7fELF\x02\x01' + bytes(12) + b'\xb7\0'
            for binary in ['robotd', 'robotctl', 'sounds', 'pet-detect', 'examples/policy-preflight']:
                (binaries / binary).write_bytes(elf)
            wheel = root / 'onnxruntime-1.23.2-cp311-cp311-manylinux_2_28_aarch64.whl'
            with zipfile.ZipFile(wheel, 'w') as archive:
                archive.writestr('onnxruntime/capi/libonnxruntime.so.1.23.2', elf)
            args = SimpleNamespace(output=root/'candidate', target=target, config=config, version='1.5.0',
                                   revision='fixture', origin='test', runtime_url='test', runtime_wheel=wheel,
                                   runtime_sha256=hashlib.sha256(wheel.read_bytes()).hexdigest(), source=source)
            with self.assertRaisesRegex(ValueError, 'license'):
                package(args)
            self.assertFalse(args.output.exists())
            with zipfile.ZipFile(wheel, 'a') as archive:
                archive.writestr('onnxruntime/LICENSE', 'runtime fixture')
            args.runtime_sha256 = hashlib.sha256(wheel.read_bytes()).hexdigest()
            package(args)
            data = json.loads((args.output / 'robotd-component.json').read_text())
            self.assertEqual(data['api_version'], 48)
            self.assertEqual(data['onnxruntime']['version'], '1.23.2')
            self.assertIn('models/pet_detect.onnx', data['files'])
            self.assertIn('licenses/robotd-LICENSE', data['files'])
