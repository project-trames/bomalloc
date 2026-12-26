"""Use the timing build's debt policy in separate untimed capacity diagnostics."""
import argparse
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent.parent)]
import diagnose
from debt import bounded

LIMITS = {"base": 0, "lend": 2048, "debt256": 256, "debt512": 512}


def source(original, mode):
    segment = diagnose.policy(original, "base" if mode == "base" else "lend")
    if mode.startswith("debt"):
        segment = bounded(segment, LIMITS[mode])
    return segment


def instrument(segment, mode):
    debt = mode.startswith("debt")
    used = "self.used()" if debt else "self.used as usize"
    entry = "    fn charge(&mut self, bytes: usize, next: usize) -> bool {"
    assert segment.count(entry) == 1
    segment = segment.replace(entry, entry + """
        if bytes <= crate::class::MAX_SMALL && self.drained != 0
            && next <= BASE_DEPTH && next * bytes <= OTHER_LIMIT {
            crate::inspect::FIRST.fetch_min(USED, core::sync::atomic::Ordering::Relaxed);
        }
""".replace("USED", used))
    mark = "        true\n    }\n}\n\n// A bin lends"
    assert segment.count(mark) == 1
    success = """        if bytes <= crate::class::MAX_SMALL {
            crate::inspect::BORROWED.fetch_add(bytes, core::sync::atomic::Ordering::Relaxed);
        }
"""
    if debt:
        success += """        let unit = if bytes <= crate::class::MAX_SMALL { crate::class::MIN } else { PAGE_SIZE };
        assert_eq!(bytes % unit, 0);
        assert_eq!(self.small_units as usize * crate::class::MIN,
            crate::inspect::BORROWED.load(core::sync::atomic::Ordering::Relaxed));
        assert!(self.used() <= Self::TOTAL);
"""
    segment = segment.replace(mark, success + mark)
    segment += """
impl PageReserve {
    pub(crate) fn stats(&self) -> (usize, u32) { (USED, self.drained) }
}
const _: () = assert!(core::mem::size_of::<PageReserve>() == 8);
const _: () = assert!(core::mem::size_of::<Option<PageReserve>>() == 12);
""".replace("USED", used)
    return segment


def run(root, output):
    with tempfile.TemporaryDirectory() as td:
        temp = Path(td)
        segment, _ = diagnose.prepare(root, temp)
        original = segment.read_text()
        probe = temp / "crates/bomalloc/src/bin/diagnose.rs"
        suite = probe.read_text()
        assert suite.count("for worker in 0..8 {") == 1
        probe.write_text(suite.replace("for worker in 0..8 {", "for worker in 0..32 {"))
        rows = []
        for mode in LIMITS:
            segment.write_text(instrument(source(original, mode), mode))
            cmd = ["cargo", "run", "--offline", "--locked", "--release", "-j1", "-p",
                   "bomalloc", "--features", "bomalloc-core/bench-counters", "--bin",
                   "diagnose", "--", mode]
            raw = subprocess.check_output(cmd, cwd=temp, text=True)
            rows.extend(csv.DictReader(io.StringIO(raw)))
    validate(rows)
    with output.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def validate(rows):
    assert len(rows) == len(LIMITS) * (32 * 5 + 16 * 5 + 2 * 3)
    seen = {}
    for row in rows:
        case = row["case"], row["step"]
        sig = tuple(row[k] for k in ("small_requests", "page_requests", "checksum"))
        assert seen.setdefault(case, sig) == sig
        borrowed = int(row["borrowed"])
        used = int(row["reserve_used"])
        assert 0 <= borrowed <= LIMITS[row["variant"]] * 1024
        assert borrowed <= used <= 2**21
        assert borrowed % 16 == 0 and (used - borrowed) % 4096 == 0
        assert 0 <= int(row["cached"]) <= int(row["capacity"]) <= 3648 * 1024
        assert 0 <= int(row["tiny_misses"]) <= int(row["misses"]) <= int(row["small_requests"])
        assert 0 <= int(row["page_search"]) <= int(row["page_requests"])
        if row["step"] == "524288":
            assert int(row["small_requests"]) + int(row["page_requests"]) == 507904
    for mode in LIMITS:
        cases = [(r["case"], r["step"]) for r in rows if r["variant"] == mode]
        assert len(cases) == len(seen) and set(cases) == set(seen)
    with (HERE.parent / "diagnose.csv").open(newline="") as stream:
        prior = [r for r in csv.DictReader(stream) if r["variant"] in ("base", "lend")]
    assert all(r in rows for r in prior)
    reference = {(r["case"], r["step"]): r for r in rows
                 if r["case"].startswith("mixed") and r["variant"] == "lend"}
    assert len(reference) == 32 * 5
    for row in rows:
        if row["case"].startswith("mixed") and row["variant"].startswith("debt"):
            assert dict(row, variant="lend") == reference[row["case"], row["step"]]


def summarize(path):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    validate(rows)
    metrics = ("misses", "tiny_misses", "small_search", "page_search", "page_direct")
    print("group variant", *metrics, "borrowed_min_bytes borrowed_max_bytes")
    for start, end in [(0, 4), (4, 8), (8, 32)]:
        cases = {f"mixed{i}" for i in range(start, end)}
        for mode in LIMITS:
            group = [r for r in rows if r["case"] in cases and r["variant"] == mode
                     and r["step"] == "524288"]
            assert len(group) == end - start
            debt = [int(r["borrowed"]) for r in group]
            print(f"{start}-{end-1}", mode, *(sum(int(r[k]) for r in group) for k in metrics),
                  min(debt), max(debt))
    print("case variant step", *metrics, "borrowed_bytes")
    for row in rows:
        if row["step"] in ("reuse", "pages_reuse", "reuse8"):
            print(*(row[k] for k in ("case", "variant", "step", *metrics, "borrowed")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerun", type=Path, help="checkout of 4dacc1e or matching sources")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.rerun and args.output:
        run(args.rerun.resolve(), args.output)
        summarize(args.output)
    elif args.rerun or args.output:
        parser.error("--rerun and --output must be used together")
    else:
        summarize(HERE / "replay.csv")
