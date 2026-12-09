import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tarfile
import paramiko

root = Path(__file__).resolve().parents[1]
name = 'zelux-imx219-isp602-arm64-20261205'
out = root / 'dist/imx219-color-repair-20261205'
package = out / name
if out.exists():
    raise RuntimeError('export directory already exists; preserve previous export')
runtime = package / 'runtime'
runtime.mkdir(parents=True)
client = paramiko.SSHClient()
client.load_system_host_keys()
client.set_missing_host_key_policy(paramiko.WarningPolicy())
client.connect('192.168.2.111', username='microduck',
               password=os.environ['ZELUX_EXPORT_SSH_PASSWORD'], timeout=10)
try:
    _, stdout, stderr = client.exec_command('readlink -f /opt/zelux/camera/isp602/current', timeout=10)
    remote = stdout.read().decode().strip()
    if stdout.channel.recv_exit_status() or remote != '/opt/zelux/camera/isp602/radxa-516fd744-imx219-1080p-interval1':
        raise RuntimeError('unexpected export source')
    with client.open_sftp() as sftp:
        before = sftp.open(remote + '/manifest.json', 'rb').read()
        for filename in ('manifest.json', 'libAWIspApi.so', 'libisp.so', 'libisp_ini.so'):
            sftp.get(remote + '/' + filename, str(runtime / filename))
        after = sftp.open(remote + '/manifest.json', 'rb').read()
        if before != after or (runtime / 'manifest.json').read_bytes() != before:
            raise RuntimeError('remote manifest changed during export')
finally:
    client.close()
spec = importlib.util.spec_from_file_location('isp_installer', root / 'tools/install-imx219-isp.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)
manifest = installer.verify(runtime)
(package / 'tools').mkdir()
for filename in ('install-imx219-isp.py', 'build-imx219-isp.py'):
    shutil.copyfile(root / 'tools' / filename, package / 'tools' / filename)
shutil.copyfile(root / 'docs/IMX219-ISP-COLOR-REPAIR.md', package / '修复说明.md')
shutil.copyfile(root / 'docs/IMX219-ISP-COLOR-REPAIR.md', out / 'IMX219-ISP-颜色修复指南.md')
evidence = dict(schema='zelux.camera-isp-export/v1',
                exported_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                source_host='192.168.2.111', source_directory=remote,
                source_changes=False, services_started=False, capture_performed=False,
                original_manifest_sha256=hashlib.sha256(before).hexdigest(),
                libraries_verified=True, elf_architecture='AArch64',
                target_hardware_acceptance=False, public_redistribution_reviewed=False,
                libraries=manifest['libraries'])
(package / 'export-evidence.json').write_text(json.dumps(evidence, indent=2) + '\n', encoding='utf-8')
entries = []
for path in sorted(package.rglob('*')):
    if path.is_file():
        entries.append(hashlib.sha256(path.read_bytes()).hexdigest() + '  ' + path.relative_to(package).as_posix())
(package / 'SHA256SUMS').write_text('\n'.join(entries) + '\n', encoding='utf-8')
archive = out / (name + '.tar.gz')
with tarfile.open(archive, 'w:gz') as tar:
    tar.add(package, arcname=name)
digest = hashlib.sha256(archive.read_bytes()).hexdigest()
(out / (archive.name + '.sha256')).write_text(digest + '  ' + archive.name + '\n', encoding='utf-8')
with tarfile.open(archive, 'r:gz') as tar:
    for line in entries:
        expected, relative = line.split('  ', 1)
        assert hashlib.sha256(tar.extractfile(name + '/' + relative).read()).hexdigest() == expected
print(json.dumps({'archive': str(archive), 'size': archive.stat().st_size,
                  'sha256': digest, 'files_verified': len(entries)}, indent=2))
