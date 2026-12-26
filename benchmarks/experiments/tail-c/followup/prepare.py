"""Materialize isolated bo-only workloads from a checkout. Inputs are read-only."""
from pathlib import Path
import shutil, subprocess, sys

src, out = (Path(a).resolve() for a in sys.argv[1:])
probes = src / 'benchmarks/experiments/tail-c/probes'
base = out / 'base'
base.mkdir(parents=True)
def copy(name):
    path = src / name
    (base / name).parent.mkdir(exist_ok=True, parents=True)
    if path.is_dir():
        shutil.copytree(path, base / name)
    else:
        shutil.copyfile(path, base / name)

def replace(p, a, b):
    path = base / ('benchmarks/src/' + p)
    text = path.read_text()
    assert text.count(a) == 1, a
    path.write_text(text.replace(a, b))

for name in ['Cargo.toml', 'Cargo.lock', 'crates', 'include', 'benchmarks/Cargo.lock']:
    copy(name)
for name in 'main.rs work.rs memory.rs ops.rs measure.rs resident.rs traffic.rs sqlite.rs bin/c-api.rs'.split():
    copy('benchmarks/src/' + name)
shutil.copyfile(probes/'retention.rs.in', base/'benchmarks/src/bin/retention.rs')
for c in ('client.c','burst.c'):
    shutil.copyfile(probes/c,base/c)
manifest = (src / 'benchmarks/Cargo.toml').read_text().split('[dependencies.bomalloc-core]')[0]
manifest = ''.join(line for line in manifest.splitlines(True) if not line.startswith(('mimalloc =','tikv-jemalloc')))
manifest += """[features]
default = ["linux-thp"]
linux-thp = ["bomalloc/linux-thp", "bomalloc-ffi/linux-thp"]
"""
(base / 'benchmarks/Cargo.toml').write_text(manifest)
p = base/'benchmarks/src/main.rs'
s = p.read_text().replace('use std::ptr::null_mut;\n','')
s = s[:s.index('        #[cfg(feature')] + s[s.index('        _ => panic!("no purge'):]
s = s[:s.index('        "mi" =>')] + s[s.index('        _ => panic!("unknown allocator'):]
p.write_text(s)
p = base/'benchmarks/src/sqlite.rs'
s=p.read_text()
s=s[:s.index('#[cfg(feature')] + s[s.index('use bomalloc_ffi'):]
s=s[:s.index('use mimalloc')] + s[s.index('use std::ffi'):]
s=s[:s.index('use tikv_')] + '\n' + s[s.index('unsafe extern "C" fn round'):]
s=s[:s.index('        "mi" =>')] + s[s.index('        _ => panic!("unknown allocator'):]
p.write_text(s)
replace('work.rs', '    let sample = name == "latency";', '''    let sample = name == "latency";
    let phase: usize = std::env::var("BO_PHASE").unwrap_or_else(|_| "0".to_string()).parse().unwrap();
    let warm: usize = std::env::var("BO_WARM").unwrap_or_else(|_| "0".to_string()).parse().unwrap();
    let seed = seed + 2 * std::env::var("BO_SKIP").unwrap_or_else(|_| "0".to_string()).parse::<usize>().unwrap();''')
replace('work.rs','sample && i.is_multiple_of(32)','sample && i >= warm && (i & 31) == phase')
replace('measure.rs', '    println!(', '''    let samples = latency.len();
    let t500 = latency.iter().filter(|&&t| t >= 500).count();
    let t1000 = latency.iter().filter(|&&t| t >= 1000).count();
    println!(''')
replace('measure.rs','"p999_ns":{p999}', '"p999_ns":{p999},"samples":{samples},"t500":{t500},"t1000":{t1000}')
subprocess.run(['cargo','metadata','--offline','--format-version','1'],
               cwd=base/'benchmarks',stdout=subprocess.DEVNULL,check=True)
for v in ['lend','cap','tiny','once']:
    dest = out/v
    shutil.copytree(base,dest)
    probe = probes / ('once.diff' if v=='once' else 'lend.diff')
    patch=probe.read_text().split('--- a/benchmarks/src/work.rs')[0]
    subprocess.run(['git','apply','--unidiff-zero','-'],input=patch,text=True,check=True,cwd=dest)
    if v not in ('cap','tiny'):
        continue
    p = dest/'crates/bomalloc-core/src/segment.rs'
    old='self.drained == 0 || next > BASE_DEPTH || next * bytes > OTHER_LIMIT'
    assert p.read_text().count(old)==1
    guard = ('self.used as usize + bytes > Self::TOTAL - Self::PER_BIN' if v=='cap'
             else 'bytes > SLICE_SIZE / BASE_DEPTH')
    p.write_text(p.read_text().replace(old,old+' || '+guard))
