"""Verify experiment schedules, sample counts and checksums, then report paired comparisons."""
from collections import defaultdict
from math import comb
from pathlib import Path
from statistics import median
import csv
import hashlib
import json
import sys

import limited
import run

ROOT = Path(__file__).resolve().parent
HOSTS = ('macos', 'linux-arm64', 'windows', 'linux-x64')


def interval(values):
    """Signed relative costs, nominal two-sided 95% bounds on the median under iid rounds."""
    values = sorted(values)
    n = len(values)
    i = max(i for i in range(n//2) if 40 * sum(comb(n, j) for j in range(i+1)) <= 2**n)
    return values[i], values[-1-i]


def samples(host,extra=False):
    folder = ROOT / host
    stem = 'limited' if extra else 'samples'
    hashes = json.loads((folder / (stem+'.hashes.json')).read_text())
    if extra:
        first = json.loads((folder / 'samples.hashes.json').read_text())
        assert all(first[k]==v for k,v in hashes.items() if not k.startswith('debt256/'))
        assert len(hashes) == 9
    for name, count in [('c-api', 5), ('bomalloc-compare', 4), ('retention', 4)]:
        assert len({v for k, v in hashes.items() if Path(k).stem == name}) == (3 if extra else count), (host, name)
    assert extra or len({v for k, v in hashes.items() if k.endswith(('.dll','.so','.dylib')) and 'bomalloc' in k}) == 2
    groups = defaultdict(lambda: defaultdict(list))
    checksums = {}
    with (folder/(stem+'.csv')).open(encoding='utf-8-sig', newline='') as raw:
        records = list(csv.DictReader(raw))
    plan = list((limited if extra else run).schedule('full'))
    assert len(records) == len(plan) == (594 if extra else 1632)
    for row, expected in zip(records, plan):
        assert all(str(value) == row[k] for k,value in expected.items()), row
        case, n = row['case'], int(row['threads'])
        if case == 'dense':
            assert int(row['reserved']) >= 0 and int(row['idle']) > int(row['before']) > 0
        else:
            sig = int(row['operations']), row['checksum']
            assert int(row['elapsed_ns']) > 0 and sig[0] > 0
            assert checksums.setdefault((case, n), sig) == sig
            if case == 'sqlite':
                assert sig == (24000, '252551276')
        if case in ('latency','steady'):
            ticks = [int(row[k]) for k in ('p50_ns','p95_ns','p99_ns','p999_ns')]
            assert ticks == sorted(ticks) and ticks[-1] > 0
            assert 0 <= int(row['t1000']) <= int(row['t500']) <= int(row['samples'])
            assert int(row['samples']) == (131072 * int(row['scale']) - int(row['warm'])) // 32 * n
        groups[row['group'], case, n][row['variant']].append(row)
    return groups


def cost(r):
    if r['case'] == 'dense':
        return (int(r['idle'])-int(r['before']))/2**20
    if r['case'] in ('latency','steady'):
        return int(r['p999_ns'])
    return int(r['elapsed_ns'])/int(r['operations'])


def rates(rows):
    total = sum(int(r['samples']) for r in rows)
    return [round(sum(int(r[k]) for r in rows)*1e6/total, 1) for k in ('t500', 't1000')]


def summary(host,extra=False):
    result = []
    for (group,case,n), variants in sorted(samples(host,extra).items()):
        base = variants['base']
        b = list(map(cost,base))
        for variant,rows in sorted(variants.items()):
            if variant == 'base':
                continue
            assert len(base) == len(rows) and len(rows) in (32, 16, 8, 24, 12, 6)
            assert all((a['batch'],a['round']) == (r['batch'],r['round']) for a,r in zip(base,rows))
            v = list(map(cost,rows))
            delta = [100*(x/y-1) for x,y in zip(v,b)]
            half = len(delta)//2
            lo, hi = interval(delta)
            line = dict(host=host, group=group, case=case, threads=n, variant=variant,
                        rounds=len(v), wins=sum(d<0 for d in delta), ties=delta.count(0),
                        base=round(median(b),3), test=round(median(v),3),
                        pct=round(median(delta),2), low=round(lo,2), high=round(hi,2),
                        first=round(median(delta[:half]),2), second=round(median(delta[half:]),2),
                        base_p99='', test_p99='', base_500='', test_500='', base_1000='', test_1000='')
            if case in ('latency','steady'):
                line['base_p99'], line['test_p99'] = [median(int(r['p99_ns']) for r in rs) for rs in (base,rows)]
                line['base_500'], line['base_1000'] = rates(base)
                line['test_500'], line['test_1000'] = rates(rows)
            result.append(line)
    return result


if __name__ == '__main__':
    manifest = ROOT/'sha256.json'
    if manifest.exists():
        for f, digest in json.loads(manifest.read_text()).items():
            assert hashlib.sha256((ROOT/f).read_bytes()).hexdigest() == digest, f
    data = [r for h in (sys.argv[1:] or HOSTS) for more in (False, True) for r in summary(h,more)]
    writer = csv.DictWriter(sys.stdout, fieldnames=list(data[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(data)
