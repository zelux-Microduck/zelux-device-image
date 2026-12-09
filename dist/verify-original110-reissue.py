import json
import os
from pathlib import Path
import subprocess
import urllib.request
import urllib.error
import paramiko

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, url):
        return None

token = subprocess.check_output([r'C:\Program Files\GitHub CLI\gh.exe', 'auth', 'token'], text=True).strip()
opener = urllib.request.build_opener(NoRedirect)
def signed_artifact(artifact):
    request = urllib.request.Request('https://api.github.com/repos/zelux-Microduck/zelux-device-image/actions/artifacts/' + str(artifact) + '/zip',
                                     headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json'})
    try:
        opener.open(request, timeout=30)
        raise RuntimeError('expected a signed artifact redirect')
    except urllib.error.HTTPError as exc:
        if exc.code != 302:
            raise
        return exc.headers['Location']

root = Path(__file__).resolve().parents[1]
payload = dict(urls=[signed_artifact(15847269240), signed_artifact(15856172309)],
               hashes=['cbb2ba57b355e79e9821aa2c548514aa1137576c49dc8f35aeb869b3028495eb',
                       '08d278dc12e0086a83e3e551f7664ca63bc67610b4fc7708577ef99456b55e5f'],
               tools={name: (root / 'tools' / name).read_text('utf-8') for name in
                      ['full_release.py', 'policy_component.py', 'robotd_component.py', 'verify-package-upgrade.py']})
remote = r'''
import hashlib, io, json, pathlib, subprocess, sys, tarfile, tempfile, urllib.request, zipfile
payload = json.loads(PAYLOAD)
with tempfile.TemporaryDirectory(prefix='zelux-reissue-check-') as directory:
    root = pathlib.Path(directory)
    tools = root / 'checks'
    tools.mkdir()
    for name, source in payload['tools'].items():
        (tools / name).write_text(source)
    packages = []
    for index, (url, expected) in enumerate(zip(payload['urls'], payload['hashes'])):
        with urllib.request.urlopen(url, timeout=120) as response:
            zipped = response.read()
        with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
            names = [name for name in archive.namelist() if name.endswith('-arm64.tar.gz')]
            assert len(names) == 1
            blob = archive.read(names[0])
        assert hashlib.sha256(blob).hexdigest() == expected
        destination = root / str(index)
        destination.mkdir()
        with tarfile.open(fileobj=io.BytesIO(blob), mode='r:gz') as archive:
            archive.extractall(destination, filter='data')
        packages.append(next(destination.iterdir()))
    result = root / 'result.json'
    subprocess.run([sys.executable, str(tools / 'verify-package-upgrade.py'), '--previous', str(packages[0]),
                    '--candidate', str(packages[1]), '--output', str(result)], check=True)
    data = json.loads(result.read_text())
    data['environment'] = 'Ubuntu 24.04 x86_64; real package component installation and repair only; no ARM binaries executed'
    data['artifacts'] = {'original_run': 47344762761, 'candidate_run': 47364944341,
                         'original_package_sha256': payload['hashes'][0], 'candidate_package_sha256': payload['hashes'][1]}
    print('VERIFICATION_JSON=' + json.dumps(data))
'''
client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect('192.168.2.110', username='qing', password=os.environ['ZELUX_BUILD_SSH_PASSWORD'], timeout=10)
stdin, stdout, stderr = client.exec_command('python3 -u -', timeout=240)
stdin.write('PAYLOAD = ' + repr(json.dumps(payload)) + '\n' + remote)
stdin.channel.shutdown_write()
output = stdout.read().decode()
errors = stderr.read().decode()
status = stdout.channel.recv_exit_status()
client.close()
if status:
    print(output)
    print(errors)
    raise SystemExit(status)
line = next(line for line in output.splitlines() if line.startswith('VERIFICATION_JSON='))
data = json.loads(line.split('=', 1)[1])
destination = root / 'dist/reissue-1.1.0-verification/upgrade-original110-verification.json'
destination.write_text(json.dumps(data, indent=2) + '\n')
print(json.dumps(data, indent=2))
