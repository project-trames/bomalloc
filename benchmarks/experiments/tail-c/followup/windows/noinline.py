"""Windows alloc16 call-boundary control. Run from the temporary build root."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parent.parent))
import repeat


def setup():
    src = Path("bundle/hold")
    shutil.copytree("bundle/once", src)
    lib = src / "crates/bomalloc/src/lib.rs"
    marker = b"#[inline(always)]\n    pub unsafe fn alloc16("
    body = lib.read_bytes()
    if b"\r\n" in body:
        marker = marker.replace(b"\n", b"\r\n")
    assert body.count(marker) == 1
    lib.write_bytes(body.replace(marker, marker.replace(b"always", b"never")))


def setup_bins(root):
    for name, origin in (("base", "base"), ("once", "hold")):
        dst = root / name
        dst.mkdir(parents=True)
        for file in ("client.exe", "burst.exe", "c-api.exe", "bomalloc_ffi.dll"):
            donor = "base" if file in ("client.exe", "burst.exe") else origin
            shutil.copyfile(Path("bin") / donor / file, dst / file)


def hashes(root):
    return {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.glob("*/*")) if p.is_file()}


def schedule(host):
    # Keep the order of C runs identical to repeat.csv, dropping only the remote controls.
    yield from (row for row in original(host) if row[0] != "remote")


def analyze(path):
    repeat.analyze("windows", path)
    meta = json.loads(path.with_suffix(".hashes.json").read_text())
    for name in ("burst.exe", "client.exe"):
        assert meta["base/" + name] == meta["once/" + name]
    for name in ("bomalloc_ffi.dll", "c-api.exe"):
        assert meta["base/" + name] != meta["once/" + name]
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 792
    for row in rows:
        role = "once" if row["label"] == "once" else "base"
        case = row["case"]
        name = "client" if case.startswith("client") else "burst" if case.startswith("burst") else "c-api"
        assert row["program_sha256"] == meta[f"{role}/{name}.exe"]


original = repeat.schedule
if __name__ == "__main__":
    repeat.schedule = schedule
    mode = sys.argv[1]
    if mode == "prepare":
        setup()
    elif mode == "run":
        root = Path("control-bin").resolve()
        setup_bins(root)
        initial = hashes(root)
        path = Path("noinline.csv")
        path.with_suffix(".hashes.json").write_bytes((json.dumps(initial, indent=2) + "\n").encode())
        repeat.trial("windows", root, path)
        assert initial == hashes(root)
    elif mode == "check":
        analyze(Path(sys.argv[2]))
    else:
        raise ValueError(mode)
