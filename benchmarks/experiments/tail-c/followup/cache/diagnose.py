"""Rebuild and run the untimed single-owner cache probes in a temporary checkout."""
import argparse
import csv
import io
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
VARIANTS = ("base", "lend", "cap", "tiny")


def policy(segment, mode):
    if mode == "base":
        return segment
    before = """        if bytes <= crate::class::MAX_SMALL
            || next * bytes > Self::PER_BIN
            || self.used as usize + bytes > Self::TOTAL
            || self.drained & Self::bit(bytes) == 0
        {"""
    guard = {
        "lend": "next * bytes > OTHER_LIMIT",
        "cap": "next * bytes > OTHER_LIMIT || self.used as usize + bytes > Self::TOTAL - Self::PER_BIN",
        "tiny": "next * bytes > OTHER_LIMIT || bytes > SLICE_SIZE / BASE_DEPTH",
    }[mode]
    after = """        if self.used as usize + bytes > Self::TOTAL {
            return false;
        }
        if bytes <= crate::class::MAX_SMALL {
            if self.drained == 0 || next > BASE_DEPTH || GUARD {
                return false;
            }
        } else if next * bytes > Self::PER_BIN || self.drained & Self::bit(bytes) == 0 {"""
    assert segment.count(before) == 1
    return segment.replace(before, after.replace("GUARD", guard))


def prepare(root, temp):
    for name in ("Cargo.toml", "Cargo.lock"):
        shutil.copyfile(root / name, temp / name)
    shutil.copytree(root / "crates", temp / "crates", ignore=shutil.ignore_patterns("target"))
    src = temp / "crates/bomalloc-core/src"
    with (src / "inspect.rs").open("a") as stream:
        stream.write("""
#[doc(hidden)]
pub static FIRST: core::sync::atomic::AtomicUsize = core::sync::atomic::AtomicUsize::new(usize::MAX);
#[doc(hidden)]
pub static BORROWED: core::sync::atomic::AtomicUsize = core::sync::atomic::AtomicUsize::new(0);
""")
    with (src / "arena.rs").open("a") as stream:
        stream.write("""
impl<S: SegmentSource> BufferedLocal<'_, S> {
    #[doc(hidden)]
    pub fn balance(&self) -> (usize, usize, u32) {
        let (used, mask) = self.page_reserve.as_ref().unwrap().stats();
        (self.budget, used, mask)
    }
}
""")
    work = (root / "benchmarks/src/work.rs").read_text()
    seq = work[work.index("fn next("):work.index("fn hot(")]
    seq += work[work.index("pub fn mixed_request("):work.index("fn mixed(")]
    probe = temp / "crates/bomalloc/src/bin"
    probe.mkdir(exist_ok=True)
    (probe / "diagnose.rs").write_text((HERE / "diagnose.rs.in").read_text() + seq)
    path = src / "segment.rs"
    text = path.read_text()
    mark = "        self.used += bytes as u32;"
    assert text.count(mark) == 1
    text = text.replace(mark, """        if bytes <= crate::class::MAX_SMALL {
            crate::inspect::BORROWED.fetch_add(bytes, core::sync::atomic::Ordering::Relaxed);
        }
""" + mark)
    text += """
impl PageReserve {
    pub(crate) fn stats(&self) -> (usize, u32) { (self.used as usize, self.drained) }
}
"""
    entry = "    fn charge(&mut self, bytes: usize, next: usize) -> bool {"
    assert text.count(entry) == 1
    text = text.replace(entry, entry + """
        if bytes <= crate::class::MAX_SMALL && self.drained != 0
            && next <= BASE_DEPTH && next * bytes <= OTHER_LIMIT {
            crate::inspect::FIRST.fetch_min(self.used as usize, core::sync::atomic::Ordering::Relaxed);
        }
""")
    return path, text


def run(root, output):
    with tempfile.TemporaryDirectory() as td:
        temp = Path(td)
        segment, original = prepare(root, temp)
        rows = []
        for mode in VARIANTS:
            segment.write_text(policy(original, mode))
            cmd = ["cargo", "run", "--locked", "--offline", "--release", "-j1", "-p",
                   "bomalloc", "--features", "bomalloc-core/bench-counters", "--bin",
                   "diagnose", "--", mode]
            data = subprocess.check_output(cmd, cwd=temp, text=True)
            rows.extend(csv.DictReader(io.StringIO(data)))
    validate(rows)
    with output.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def validate(rows):
    seen = {}
    assert len(rows) == 504
    for row in rows:
        variant = row["variant"]
        key = row["case"], row["step"]
        sig = tuple(row[k] for k in ("small_requests", "page_requests", "checksum"))
        assert seen.setdefault(key, sig) == sig
        borrowed = int(row["borrowed"])
        used = int(row["reserve_used"])
        assert 0 <= borrowed <= used <= 2 * 1024 * 1024
        assert int(row["capacity"]) <= 3648 * 1024
        assert 0 <= int(row["tiny_misses"]) <= int(row["misses"]) <= int(row["small_requests"])
        assert 0 <= int(row["page_search"]) <= int(row["page_requests"])
        if row["step"] == "524288":
            assert int(row["first_used"]) >= 512 * 1024
            assert int(row["small_requests"]) + int(row["page_requests"]) == 507904
            if variant == "cap":
                assert not borrowed
        assert borrowed <= {"base": 0, "lend": 2**21, "cap": 512 * 1024,
                           "tiny": 5376 * 63}[variant]
    for variant in VARIANTS:
        cases = [(r["case"], r["step"]) for r in rows if r["variant"] == variant]
        assert len(cases) == len(seen) and set(cases) == set(seen)


def summarize(path):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    validate(rows)
    print("variant worker_begin misses tiny_misses small_search page_search page_direct")
    for variant in VARIANTS:
        for start in (0, 4):
            workers = {f"mixed{i}" for i in range(start, start + 4)}
            samples = [r for r in rows if r["case"] in workers and r["variant"] == variant
                       and r["step"] == "524288"]
            columns = ("misses", "tiny_misses", "small_search", "page_search", "page_direct")
            print(variant, start, *(sum(int(r[k]) for r in samples) for k in columns))
    print("case variant step misses page_search borrowed_bytes first_used_bytes")
    for row in rows:
        if row["step"] in ("524288", "reuse", "reuse8"):
            print(*(row[k] for k in ("case", "variant", "step", "misses", "page_search",
                                     "borrowed", "first_used")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerun", type=Path, help="checkout of 4dacc1e or matching sources")
    parser.add_argument("--output", type=Path, help="destination for the new CSV")
    args = parser.parse_args()
    if args.rerun and args.output:
        run(args.rerun.resolve(), args.output)
        summarize(args.output)
    elif args.rerun or args.output:
        parser.error("--rerun and --output must be used together")
    else:
        summarize(HERE / "diagnose.csv")
