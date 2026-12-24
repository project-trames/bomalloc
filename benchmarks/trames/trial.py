#!/usr/bin/env python3
"""Reproducible global allocator trials with a local, pinned Trames checkout."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
import run

REVISION = '7573fc4804fa6386effdd7234bf5af753288f2f0'
RUNTIME = HERE / 'runtime'
SNAPSHOT = '8171a62f3b27b27d228584db7780d193e507863275fe61ec1d5b1a054b979413'
PARTS = ['Cargo.toml', *['crates/trames-' + name for name in ('memory', 'execution', 'platform', 'shared')]]
CASES = [('sparse', 1), ('sparse', 4), ('remap', 1), ('remap', 4),
         ('fork', 1), ('fork', 4), ('handoff', 2)]
ITERATIONS = {'sparse': 32768, 'remap': 2048, 'fork': 4096, 'handoff': 4096}
ROUNDS, SEED = 8, 1729
KEYS = ['case', 'threads', 'round', 'order', 'allocator', 'operations', 'elapsed_ns', 'checksum']


def digest(directory, files):
    h = hashlib.sha256()
    for path in sorted(files):
        h.update(path.relative_to(directory).as_posix().encode() + b'\0' + path.read_bytes() + b'\0')
    return h.hexdigest()


def verify_runtime(path):
    files = [p for p in path.rglob('*') if p.is_file()]
    if digest(path, files) != SNAPSHOT:
        raise ValueError(f'Expected unmodified runtime {REVISION} in {path}')


def prepare(repository):
    if RUNTIME.exists():
        verify_runtime(RUNTIME)
        return
    data = subprocess.check_output(['git', '-C', repository, 'archive', '--format=tar', REVISION, *PARTS])
    with tempfile.TemporaryDirectory(dir=HERE) as temp:
        staging = Path(temp) / 'runtime'
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            for item in archive:
                if item.isdir():
                    continue
                name = Path(item.name)
                if not item.isfile() or name.is_absolute() or '..' in name.parts:
                    raise ValueError('unexpected file in pinned source')
                dest = staging / name
                dest.parent.mkdir(exist_ok=True, parents=True)
                with dest.open('xb') as out:
                    out.write(archive.extractfile(item).read())
        verify_runtime(staging)
        staging.rename(RUNTIME)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_hash():
    files = [ROOT / 'Cargo.toml', HERE / 'Cargo.lock', HERE / 'trial.py', HERE.parent / 'run.py']
    for project in (ROOT / 'crates/bomalloc-core', ROOT / 'crates/bomalloc', HERE):
        files.extend([project / 'Cargo.toml', *(project / 'src').rglob('*.rs')])
    return digest(ROOT, files)


def expected(case, n):
    k = ITERATIONS[case]
    workers = 1 if case == 'handoff' else n
    if case == 'sparse':
        total = k << 30
    elif case == 'remap':
        total = 32 * (k * (k + 1) // 2) + k * sum(range(32))
    else:
        # Each of the sixteen offsets visits all 256 pages equally.
        assert k % 256 == 0
        total = 16 * (k // 256 * sum(range(256)) + 2 * k + k * (k - 1) // 2)
    return workers * k, workers * total


def collect(out, label):
    verify_runtime(RUNTIME)
    before = source_hash()
    out.mkdir(parents=True, exist_ok=False)
    build = HERE / 'target'
    subprocess.run(['cargo', 'build', '--bins', '--release', '--locked', '--target-dir', build, '-j3'],
                   cwd=HERE, check=True)
    binaries = {a: build / 'release' / ('mm-' + a) for a in run.NAMES}
    hashes = {a: sha(p) for a, p in binaries.items()}
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ('MIMALLOC_', 'MALLOC_', '_RJEM_', 'JEMALLOC_', 'DYLD_', 'LD_PRELOAD', 'Malloc'))}
    meta = dict(runtime=REVISION, runtime_sha256=SNAPSHOT, source_sha256=before,
                label=label or platform.system() + ' ' + platform.machine(), cpus=os.cpu_count(),
                arch=platform.machine(), os=platform.system(), os_release=platform.release(),
                page_bytes=os.sysconf('SC_PAGE_SIZE'), python=platform.python_version(),
                rustc=subprocess.check_output(['rustc', '-V'], text=True, cwd=HERE).strip(),
                rustflags=os.getenv('RUSTFLAGS', ''), binary_sha256=hashes,
                started_utc=datetime.now(timezone.utc).isoformat(), iterations=ITERATIONS,
                rounds=ROUNDS, seed=SEED)
    with (out / 'raw.csv').open('x', newline='') as f:
        writer = csv.DictWriter(f, KEYS, lineterminator='\n')
        writer.writeheader()
        for r, (case, n), order, allocator in run.schedule(CASES, ROUNDS, SEED):
            cmd = [binaries[allocator], case, str(n), str(ITERATIONS[case])]
            text = subprocess.check_output(cmd, env=env, timeout=120, text=True)
            row = {k: int(v) for k, v in (s.split('=') for s in text.split())}
            if (row['operations'], row['checksum']) != expected(case, n) or row['elapsed_ns'] <= 0:
                raise ValueError(f'incorrect work in {cmd}')
            writer.writerow(dict(row, case=case, threads=n, round=r, order=order, allocator=allocator))
            f.flush()
    verify_runtime(RUNTIME)
    if before != source_hash() or hashes != {a: sha(p) for a, p in binaries.items()}:
        raise RuntimeError('measurement inputs changed')
    meta['raw_sha256'] = sha(out / 'raw.csv')
    (out / 'environment.json').write_text(json.dumps(meta, indent=2) + '\n')


def render(out, verify):
    meta = json.loads((out / 'environment.json').read_text())
    if (meta['runtime'] != REVISION or meta['runtime_sha256'] != SNAPSHOT
            or (verify and meta['source_sha256'] != source_hash())
            or meta['raw_sha256'] != sha(out / 'raw.csv') or meta['rounds'] != ROUNDS
            or meta['seed'] != SEED or meta['iterations'] != ITERATIONS):
        raise ValueError('recording metadata mismatch')
    with (out / 'raw.csv').open() as f:
        rows = list(csv.DictReader(f))
    order = [(int(r['round']), (r['case'], int(r['threads'])), int(r['order']), r['allocator']) for r in rows]
    if order != list(run.schedule(CASES, ROUNDS, SEED)):
        raise ValueError('unexpected order or missing sample')
    groups = {}
    for row, (_, (case, n), _, allocator) in zip(rows, order):
        work = int(row['operations']), int(row['checksum'])
        if work != expected(case, n) or int(row['elapsed_ns']) <= 0:
            raise ValueError('inconsistent work')
        groups.setdefault((case, n, allocator), []).append(int(row['elapsed_ns']) / work[0] / 1000)
    lines = ['# ' + meta['label'], '', '[Workload definitions](../../README.md) · '
             '[CSV](raw.csv) · [Environment](environment.json)', '',
             'Median wall microseconds per completed operation across all workers. Lower is better. '
             'Ratios divide peer time by bomalloc time. Counts show paired wins for bomalloc over '
             'mimalloc, jemalloc and System in eight rounds. Relative MAD uses the allocator column order.', '',
             '| Case | Workers | bomalloc | mimalloc | jemalloc | System | vs mi | vs je | vs sys | Wins | MAD % |',
             '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |']
    for case, n in CASES:
        cells = [groups[case, n, a] for a in run.NAMES]
        times = [median(xs) for xs in cells]
        mad = [median(abs(x - m) for x in xs) * 100 / m for xs, m in zip(cells, times)]
        wins = [sum(b < p for b, p in zip(cells[0], peers)) for peers in cells[1:]]
        vals = [case, str(n), *[f'{m:.3f}' for m in times], *[f'{m/times[0]:.2f}×' for m in times[1:]],
                ' / '.join(map(str, wins)), ' / '.join(f'{m:.1f}' for m in mad)]
        lines.append('| ' + ' | '.join(vals) + ' |')
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--prepare', type=Path, metavar='RUNTIME_REPO')
    action.add_argument('--record', type=Path, metavar='NEW_DIR')
    action.add_argument('--check', type=Path, metavar='RESULT_DIR')
    parser.add_argument('--label')
    parser.add_argument('--verify-source', action='store_true')
    args = parser.parse_args()
    if args.prepare:
        prepare(args.prepare)
    elif args.record:
        collect(args.record, args.label)
        (args.record / 'README.md').write_text(render(args.record, True))
    else:
        if (args.check / 'README.md').read_text() != render(args.check, args.verify_source):
            raise ValueError('report differs from the recorded results')
        print(f'Checked {len(CASES) * ROUNDS * len(run.NAMES)} Trames samples in {args.check.name}')
