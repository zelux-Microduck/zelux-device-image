from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import check_component_ci as gate


class ComponentCITests(unittest.TestCase):
    sources = {'sources': {'fan': 'a' * 40, 'policies': 'b' * 40}}

    def run_record(self, name, revision, **changes):
        result = dict(id=21, run_number=2, run_attempt=1, head_sha=revision,
                      head_repository={'full_name': f'zelux-Microduck/zelux-{name}'},
                      event='push', status='completed', conclusion='success', html_url='https://github.com/run')
        result.update(changes)
        return result

    def test_success_records_every_exact_pin_and_run(self):
        report = gate.check(self.sources, lambda n, r: [self.run_record(n, r)])
        self.assertTrue(report['passed'])
        self.assertEqual(len(report['components']), 2)
        self.assertTrue(all(item['run_id'] == 21 for item in report['components']))

    def test_missing_wrong_commit_fork_and_pr_do_not_qualify(self):
        for change in ({'head_sha': 'c' * 40}, {'event': 'pull_request'},
                       {'head_repository': {'full_name': 'someone/fork'}}):
            report = gate.check(self.sources, lambda n, r: [self.run_record(n, r, **change)])
            self.assertFalse(report['passed'])
        self.assertFalse(gate.check(self.sources, lambda n, r: [])['passed'])

    def test_latest_red_pending_cancelled_skipped_and_rerun_block_old_green(self):
        for change in ({'conclusion': 'failure'}, {'status': 'in_progress', 'conclusion': None},
                       {'conclusion': 'cancelled'}, {'conclusion': 'skipped'},
                       {'run_number': 1, 'run_attempt': 2, 'conclusion': 'failure'}):
            report = gate.check(self.sources, lambda n, r: [
                self.run_record(n, r, run_number=1), self.run_record(n, r, **change)])
            self.assertFalse(report['passed'])

    def test_manual_ci_is_accepted_and_api_failure_blocks(self):
        self.assertTrue(gate.check(self.sources, lambda n, r: [
            self.run_record(n, r, event='workflow_dispatch')])['passed'])
        def unavailable(*args):
            raise ValueError('GitHub is unavailable')
        report = gate.check(self.sources, unavailable)
        self.assertFalse(report['passed'])
        self.assertEqual(len(report['components']), 2)

    def test_http_failure_does_not_echo_response_or_credentials(self):
        with patch.object(gate.urllib.request, 'urlopen', side_effect=urllib.error.HTTPError(
                'https://api.github.com', 403, 'secret-body', {}, None)):
            with self.assertRaisesRegex(ValueError, 'HTTP 403') as raised:
                gate.fetch_runs('fan', 'a' * 40)
            self.assertNotIn('secret-body', str(raised.exception))


if __name__ == '__main__':
    unittest.main()
