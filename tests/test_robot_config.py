"""Offline configuration helper never probes UART or starts robotd."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path
from unittest import IsolatedAsyncioTestCase

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader('robot_config_helper', str(ROOT / 'overlay/usr/local/sbin/zelux-robot-configd'))
spec = importlib.util.spec_from_loader(loader.name, loader)
helper = importlib.util.module_from_spec(spec)
loader.exec_module(helper)


class OfflineConfigTests(IsolatedAsyncioTestCase):
    async def test_stopped_service_save_uses_fixed_binary_and_no_service_start(self):
        calls = []
        async def runner(*args):
            calls.append(args)
            if args[0] == '/usr/bin/systemctl':
                return 'inactive'
            return json.dumps({'accepted': True, 'schema': 'zelux.servo-protocol/v1',
                               'daemon_running': False, 'runtime': None, 'saved': 'feetech-sts'})
        result = await helper.dispatch({'action': 'save', 'protocol': 'feetech-sts',
                                        'expected': 'dynamixel2', 'confirmed': True}, runner)
        self.assertFalse(result['daemon_running'])
        self.assertEqual(calls[1], (helper.ROBOTCTL, 'servo-config', '--protocol', 'feetech-sts',
                                   '--expected', 'dynamixel2', '--confirmed'))
        self.assertEqual(calls[0][1], 'show')

    async def test_live_or_transitioning_service_never_runs_editor(self):
        for state in ('active', 'activating', 'deactivating', 'reloading', '', 'unknown'):
            calls = []
            async def runner(*args):
                calls.append(args)
                return state
            with self.assertRaises(ValueError):
                await helper.dispatch({'action': 'status'}, runner)
            self.assertEqual(len(calls), 1)

    async def test_invalid_and_unconfirmed_requests_never_execute(self):
        async def runner(*args):
            self.fail('invalid request executed a process')
        for request in ({'action': 'restart'}, {'action': 'start'}, {'action': 'status', 'path': '/tmp/x'},
                        {'action': 'save', 'protocol': 'feetech-sts', 'expected': 'dynamixel2'},
                        {'action': 'save', 'protocol': '--help', 'expected': 'dynamixel2', 'confirmed': True}):
            with self.assertRaises(ValueError):
                await helper.dispatch(request, runner)

    async def test_editor_failures_are_not_reported_as_saved(self):
        for response in ('{}', 'not json', '{"accepted":false}'):
            async def runner(*args):
                return 'inactive' if args[0] == '/usr/bin/systemctl' else response
            with self.assertRaises(ValueError):
                await helper.dispatch({'action': 'status'}, runner)

    def test_helper_is_installed_and_sandboxed_without_agent_write_access(self):
        unit = (ROOT / 'overlay/etc/systemd/system/zelux-robot-configd.service').read_text('utf-8')
        self.assertIn('User=root', unit)
        self.assertIn('ProtectSystem=strict', unit)
        self.assertIn('/etc/robot', unit)
        self.assertIn('zelux-robot-configd', (ROOT / 'install.sh').read_text('utf-8'))
        self.assertIn('zelux-robot-configd', (ROOT / 'build-image.sh').read_text('utf-8'))
        self.assertIn('zelux-robot-configd', (ROOT / 'build-from-armbian.sh').read_text('utf-8'))
