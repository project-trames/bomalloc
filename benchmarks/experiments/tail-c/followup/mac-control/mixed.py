"""Interleave the original and bo-only build for the callback case that disagreed."""
import csv
import hashlib
import itertools
import json
from math import sqrt
from pathlib import Path
import random
from statistics import median
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from analyze import interval

SEED = 182702
N = 72


def schedule():
    rng = random.Random(SEED)
    for i in range(N):
        if not i%6:
            orders = {}
            for build in ('original','bo-only'):
                cases = list(itertools.permutations(('base','control','once')))
                rng.shuffle(cases)
                orders[build] = cases
        for build in rng.sample(list(orders), 2):
            for position, label in enumerate(orders[build][i%6],1):
                yield i+1,build,position,label


def trial(original, slim, output):
    with output.open('x',newline='') as stream:
        writer = csv.writer(stream,lineterminator='\n')
        writer.writerow('round build position label checksum operations elapsed_ns program'.split())
        for i,build,pos,label in schedule():
            v = 'base' if label == 'control' else label
            exe = original/v if build=='original' else slim/v/'c-api'
            result = json.loads(subprocess.check_output([exe,'bo','c-mixed','4']))
            writer.writerow([i,build,pos,label,result['checksum'],result['operations'],
                             result['elapsed_ns'],hashlib.sha256(exe.read_bytes()).hexdigest()])


def check(path):
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    assert [(int(r['round']),r['build'],int(r['position']),r['label']) for r in rows] == list(schedule())
    assert {(r['operations'],r['checksum']) for r in rows} == {('1048576','549773115392')}
    for build in ('original','bo-only'):
        same = [r for r in rows if r['build']==build]
        data = {(int(r['round']),r['label']):int(r['elapsed_ns']) for r in same}
        changes,controls = [], []
        for r in range(1,N+1):
            a,b,x = (data[r,j] for j in ('base','control','once'))
            changes.append(100*(x/sqrt(a*b)-1))
            controls.append(100*(b/a-1))
        print(build, 'median, 95% limits, A/A', *(round(x,2) for x in
              (median(changes),*interval(changes),median(controls))))


if __name__=='__main__':
    path=Path(__file__).with_name('mixed.csv')
    if len(sys.argv)>1:
        path=Path(sys.argv[3])
        trial(Path(sys.argv[1]),Path(sys.argv[2]),path)
    check(path)
