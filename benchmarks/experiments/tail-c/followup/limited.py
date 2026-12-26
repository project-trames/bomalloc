"""Out-of-sample budget comparison, reusing the first round binaries and runner."""
import csv
import hashlib
import itertools
import json
import os
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run

VARIANTS = ('base','lend','debt256')
PRIMARY = [('latency',4,4),('steady',4,4),('mixed',4,4),('remote',4,2)]
OTHERS = [('small-random',1,4),('medium',4,2),('medium-random',4,1),('shuffled',4,1),
          ('resize-256',1,2),('c-mixed',1,4),('sqlite',1,2),('latency',1,4)]


def schedule(mode):
    assert mode == 'full'
    rng = random.Random(812475)
    for group,rounds,cases in [('new',24,PRIMARY),('checks',12,OTHERS),('rss',6,[('dense',16,1)])]:
        for r in range(rounds):
            if r%6==0:
                orders = {}
                for case in cases:
                    perms = list(itertools.permutations(VARIANTS))
                    rng.shuffle(perms)
                    orders[case] = perms
            for item in rng.sample(cases, len(cases)):
                case,n,scale = item
                for i,v in enumerate(orders[item][r%6]):
                    yield dict(group=group, batch=1+int(r>=rounds//2), round=r+1, position=i+1,
                               case=case, threads=n, scale=scale, variant=v,
                               phase=(r*17+3)%32 if case in ('latency','steady') else 0,
                               skip=8+4*r if case in ('latency','steady','small-random','mixed') else 0,
                               warm=16384 if case=='steady' else 0)


def trial(root,path):
    hashes={}
    for v in VARIANTS:
        for stem in ('c-api','bomalloc-compare','retention'):
            exe = root / v / (stem + ('.exe' if os.name=='nt' else ''))
            hashes[v+'/'+exe.name] = hashlib.sha256(exe.read_bytes()).hexdigest()
    path.with_suffix('.hashes.json').write_text(json.dumps(hashes,indent=2)+'\n')
    with path.open('x',newline='') as out:
        writer = csv.DictWriter(out, fieldnames=run.FIELDS,lineterminator='\n')
        writer.writeheader()
        for i, row in enumerate(schedule('full'),1):
            writer.writerow({**row,**run.execute(root,row)})
            out.flush()
    print('done',i,flush=True)


if __name__=='__main__':
    trial(Path(sys.argv[1]).resolve(),Path(sys.argv[2]))
