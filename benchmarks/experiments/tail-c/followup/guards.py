"""Three-process repeat with the bounded policy on the two x86 machines."""
from pathlib import Path
import random
import itertools
import hashlib
import csv
import sys

from run import execute
from analyze import interval
from statistics import median
from math import sqrt

CASES=('medium-random','remote','shuffled')
N=36


def schedule():
    rng=random.Random(320018)
    for r in range(N):
        if r%6==0:
            perms={}
            for case in CASES:
                options=list(itertools.permutations(('base','control','debt256')))
                rng.shuffle(options)
                perms[case]=options
        for case in rng.sample(CASES,3):
            for i,v in enumerate(perms[case][r%6]):
                yield case,r+1,i+1,v


def trial(root, path):
    with path.open('x',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow('case round position label elapsed_ns operations sha256'.split())
        for case,r,i,v in schedule():
            role='base' if v=='control' else v
            exe=root/role/('bomalloc-compare.exe' if sys.platform=='win32' else 'bomalloc-compare')
            result=execute(root,dict(case=case,threads=4,scale=2,variant=role,phase=0,warm=0,skip=0))
            w.writerow([case,r,i,v,result['elapsed_ns'],result['operations'],hashlib.sha256(exe.read_bytes()).hexdigest()])
            f.flush()


def check(path):
    with path.open() as f:
        rows=list(csv.DictReader(f))
    assert [(r['case'],int(r['round']),int(r['position']),r['label']) for r in rows]==list(schedule())
    for case in CASES:
        selected=[r for r in rows if r['case']==case]
        assert len({x['operations'] for x in selected})==1
        t={(int(x['round']),x['label']):int(x['elapsed_ns']) for x in selected}
        d,aa=[],[]
        for i in range(1,N+1):
            a,b,x=(t[i,j] for j in ('base','control','debt256'))
            d.append(100*(x/sqrt(a*b)-1))
            aa.append(100*(b/a-1))
        print(path.parent.name,case,'pct low high AA',*[round(v,2) for v in (median(d),*interval(d),median(aa))])


if __name__=='__main__':
    if len(sys.argv)>1:
        path=Path(sys.argv[2])
        trial(Path(sys.argv[1]).resolve(),path)
        check(path)
    else:
        for host in ('windows','linux-x64'):
            check(Path(__file__).resolve().parent/host/'guards.csv')
