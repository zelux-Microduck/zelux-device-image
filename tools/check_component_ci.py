#!/usr/bin/env python3
"""Require successful component CI on exact release pins; never dispatch or publish."""
import argparse
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.dont_write_bytecode = True
from full_release import read_sources

ROOT = Path(__file__).resolve().parents[1]
OWNER = 'zelux-Microduck'


def fetch_runs(name, revision):
    query = urllib.parse.urlencode({'head_sha': revision, 'per_page': 100})
    url = f'https://api.github.com/repos/{OWNER}/zelux-{name}/actions/workflows/ci.yml/runs?{query}'
    headers = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28',
               'User-Agent': 'zelux-release-ci-gate'}
    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if token:
        headers['Authorization'] = 'Bearer ' + token
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        raise ValueError(f'{name}: GitHub CI lookup failed (HTTP {exc.code}); check workflow and repository access') from None
    except (OSError, ValueError) as exc:
        raise ValueError(f'{name}: unable to read GitHub CI result ({type(exc).__name__})') from None
    if not isinstance(data, dict) or not isinstance(data.get('workflow_runs'), list):
        raise ValueError(f'{name}: malformed GitHub CI response')
    return data['workflow_runs']


def check(sources, fetch=fetch_runs):
    results = []
    for name, revision in sorted(sources['sources'].items()):
        repo = f'{OWNER}/zelux-{name}'
        try:
            # PR workflows can run a synthetic merge or untrusted fork. Only the
            # repository's push/manual runs certify a source pin for release.
            matches = [run for run in fetch(name, revision)
                       if run.get('head_sha') == revision
                       and run.get('head_repository', {}).get('full_name') == repo
                       and run.get('event') in ('push', 'workflow_dispatch')]
            if not matches:
                raise ValueError('no push/manual CI result for this exact commit')
            # Never fall back to an old green run while a newer run is red/pending.
            latest = max(matches, key=lambda run: (run['run_number'], run.get('run_attempt', 1)))
            passed = latest.get('status') == 'completed' and latest.get('conclusion') == 'success'
            results.append(dict(component=name, revision=revision, passed=passed,
                                run_id=latest['id'], run_attempt=latest.get('run_attempt', 1),
                                status=latest.get('status'), conclusion=latest.get('conclusion'),
                                url=latest.get('html_url')))
        except (ValueError, KeyError, TypeError) as exc:
            results.append(dict(component=name, revision=revision, passed=False, error=str(exc)))
    return dict(schema='zelux.component-ci-evidence/v1',
                passed=bool(results) and all(item['passed'] for item in results), components=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sources', type=Path, default=ROOT / 'release/sources.lock.json')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = check(read_sources(args.sources))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, sort_keys=True, indent=2) + '\n', encoding='utf-8')
    for item in report['components']:
        detail = item.get('error') or f"{item['status']}/{item['conclusion']}"
        print(f"{item['component']} {item['revision']}: {detail}")
    if not report['passed']:
        raise SystemExit('Release blocked: every pinned component must have successful ci.yml on that exact commit')


if __name__ == '__main__':
    main()
