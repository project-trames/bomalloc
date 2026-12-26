"""Extra three-process paired controls for the most uncertain paths."""
from pathlib import Path
from statistics import median
from collections import defaultdict
from math import sqrt
import csv
import hashlib
import itertools
import os
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import execute

FIELDS = 'case round position label elapsed_ns operations checksum program_sha256'.split()
PLANS = {
    'windows': (24, ['client16','client32','client64','client128','client256','client4096','client8192',
                     'client0','burst64','c-resize','sqlite']),
    'linux-x64': (18, ['client32','client64','client256','client4096','medium','medium-random']),
    'macos': (24, ['c-mixed']),
    'linux-arm64': (24, ['burst8192']),
}


CACHE = ('remote','medium','medium-random')


def schedule(host):
    rng = random.Random(31572)
    n, cases = PLANS[host]
    for r in range(48):
        active = (cases if r < n else []) + ['remote']
        if r % 6 == 0:
            orders = {}
            for case in active:
                perms = list(itertools.permutations(('base','control','lend' if case in CACHE else 'once')))
                rng.shuffle(perms)
                orders[case] = perms
        for case in rng.sample(active, len(active)):
            for i, label in enumerate(orders[case][r%6]):
                yield case, r+1, i+1, label


def trial(host, root, path):
    with path.open('x', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(FIELDS)
        for case, r, i, label in schedule(host):
            role = 'base' if label=='control' else label
            program = ('bomalloc-compare' if case in CACHE else 'client' if case.startswith('client')
                       else 'burst' if case.startswith('burst') else 'c-api')
            row = dict(case=case,variant=role,threads=4 if case in CACHE else 1,scale=1 if case=='medium-random' else 4,
                       phase=0,skip=0,warm=0)
            result = execute(root, row)
            exe = root/role/(program+('.exe' if os.name=='nt' else ''))
            digest = hashlib.sha256(exe.read_bytes()).hexdigest()
            writer.writerow([case,r,i,label,result['elapsed_ns'],result['operations'],result.get('checksum',''),digest])
            f.flush()
    analyze(host,path)


def analyze(host, path):
    from analyze import interval
    data = defaultdict(dict)
    checks = {}
    drivers = {}
    with path.open(newline='') as f:
        rows = list(csv.DictReader(f))
    assert [(x['case'],int(x['round']),int(x['position']),x['label']) for x in rows] == list(schedule(host))
    for x in rows:
        case, r, label = x['case'], int(x['round']), x['label']
        program = 'same' if case.startswith(('client','burst')) or label=='control' else label
        if label == 'base' and not case.startswith(('client','burst')):
            program = 'same'
        assert drivers.setdefault((case,program),x['program_sha256']) == x['program_sha256']
        sig = x['operations'],x['checksum']
        assert checks.setdefault(case,sig)==sig
        data[case,r][label]=int(x['elapsed_ns'])/int(x['operations'])
    for case in checks:
        var = 'lend' if case in CACHE else 'once'
        a = [d for (c,r),d in sorted(data.items()) if c==case]
        deltas = [100*(d[var]/sqrt(d['base']*d['control'])-1) for d in a]
        control = [100*(d['control']/d['base']-1) for d in a]
        lo,hi = interval(deltas)
        h = len(deltas)//2
        print(host,case,len(a),f"{median(deltas):+.2f}% [{lo:+.2f},{hi:+.2f}]",
              f"AA {median(control):+.2f}% halves {median(deltas[:h]):+.2f} {median(deltas[h:]):+.2f}")


if __name__=='__main__':
    if len(sys.argv)==4:
        trial(sys.argv[1],Path(sys.argv[2]).resolve(),Path(sys.argv[3]))
    else:
        for platform in PLANS:
            analyze(platform,Path(__file__).resolve().parent/platform/'repeat.csv')
