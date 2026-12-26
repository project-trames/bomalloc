"""Verify archived schedules, original executables' recorded hashes and summaries offline."""
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def read(path):
    return json.loads((ROOT/path).read_text())


def rows(file):
    with (ROOT/file).open(newline='') as f:
        return list(csv.DictReader(f))


def run(*args):
    return subprocess.check_output([sys.executable, '-B', *args], cwd=ROOT, text=True)


def main():
    assert __debug__, 'Use Python with assertions enabled'
    for name, expected in read('sha256.json').items():
        assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == expected, name
    assert run('analyze.py') == (ROOT/'comparison.csv').read_text()
    total = 0
    for host in ('macos','linux-arm64','windows','linux-x64'):
        folder = Path(host)
        signatures = read(folder/'samples.hashes.json')
        extra = read(folder/'limited.hashes.json')
        ext = '.exe' if host == 'windows' else ''
        for r in rows(folder/'repeat.csv'):
            case, label = r['case'], r['label']
            if label == 'control':
                label = 'base'
            if case.startswith(('client','burst')):
                label = 'base'
                exe = 'client' if case.startswith('client') else 'burst'
            elif case in ('medium-random', 'medium', 'remote'):
                exe = 'bomalloc-compare'
            else:
                exe = 'c-api'
            assert r['program_sha256'] == signatures[f'{label}/{exe}{ext}'], (host,case,label)
        if host in ('windows','linux-x64'):
            for r in rows(folder/'guards.csv'):
                label = 'debt256' if r['label']=='debt256' else 'base'
                assert r['sha256'] == extra[f'{label}/bomalloc-compare{ext}']
        count = sum(len(rows(f)) for f in (ROOT/host).glob('*.csv'))
        print(host, count)
        total += count
    slim = read('macos/samples.hashes.json')
    full = read('mac-control/hashes.json')
    for r in rows('mac-control/mixed.csv'):
        label = 'once' if r['label']=='once' else 'base'
        expected = slim[label+'/c-api'] if r['build']=='bo-only' else full['bin/'+label]
        assert r['program']==expected
    total += sum(len(rows(p)) for p in (ROOT/'mac-control').glob('*.csv'))
    assert total == 14592, total
    for args in [('repeat.py',), ('guards.py',), ('windows/noinline.py','check','windows/noinline.csv'),
                 ('cache/diagnose.py',), ('cache/debt/replay.py',),
                 ('mac-control/analyze.py',), ('mac-control/mixed.py',)]:
        run(*args)
    print('Validated',total,'process records and 504 + 984 untimed checkpoints')


if __name__ == '__main__':
    main()
