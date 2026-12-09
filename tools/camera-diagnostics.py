#!/usr/bin/env python3
"""Read-only CSI/V4L2 evidence. No probing I2C, config writes or service restarts."""
import json
from pathlib import Path
import shutil
import subprocess


def command(args):
    if not shutil.which(args[0]):
        return {'command': args, 'status': 'tool_missing'}
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=12)
        return {'command': args, 'returncode': result.returncode,
                'stdout': result.stdout[-24000:], 'stderr': result.stderr[-4000:]}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {'command': args, 'error': str(error)}


def imx219_nodes(root):
    sensors = {}
    for pattern in ('compatible', 'sensor@*/sensor*_mname'):
        for prop in root.rglob(pattern):
            try:
                value = prop.read_bytes().decode(errors='replace').rstrip('\0')
                if 'imx219' not in value.lower():
                    continue
                node = prop.parent
                path = node.relative_to(root).as_posix()
                if path not in sensors:
                    compatible, status = node / 'compatible', node / 'status'
                    sensors[path] = {
                        'node': path,
                        'compatible': compatible.read_bytes().decode(errors='replace').rstrip('\0') if compatible.exists() else None,
                        'status': status.read_bytes().decode(errors='replace').rstrip('\0') if status.exists() else 'okay (implicit)',
                    }
                if prop.name != 'compatible':
                    sensors[path]['module'] = value
            except OSError:
                continue
    return [sensors[path] for path in sorted(sensors)]


def main():
    root = Path('/sys/firmware/devicetree/base')
    model = root / 'model'
    devices = sorted(Path('/dev').glob('video*'))
    media = sorted(Path('/dev').glob('media*'))
    results = [command(['uname', '-a']), command(['v4l2-ctl', '--list-devices'])]
    # Avoid sweeping every vendor control while the sensor is uninitialized.
    results += [command(['v4l2-ctl', '-d', str(device), '--list-formats']) for device in devices]
    results += [command(['media-ctl', '-d', str(device), '-p']) for device in media]
    for tool in ('cam', 'rpicam-still', 'libcamera-still'):
        results.append(command([tool, '-l' if tool == 'cam' else '--list-cameras']))
    kernel = command(['dmesg', '--color=never'])
    if 'stdout' in kernel:
        kernel['stdout'] = '\n'.join(line for line in kernel['stdout'].splitlines()
                                     if any(word in line.lower() for word in ('imx219', 'camera', 'csi', 'mipi', 'vin', 'isp')))
    results.append(kernel)
    print(json.dumps({'schema': 'zelux.camera-diagnostics/v1', 'read_only': True,
                      'model': model.read_bytes().decode(errors='replace').rstrip('\0') if model.exists() else None,
                      'imx219_nodes': imx219_nodes(root), 'checks': results}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
