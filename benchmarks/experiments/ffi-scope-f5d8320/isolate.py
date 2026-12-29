"""Generate private C-side crates only inside an archived workspace."""

import os
import shutil
import sys
from pathlib import Path

from grow import apply
from variant import ARENA, SEGMENT, FFI, HOST, CORE, edit, splice, template

MODES = ["base", "own", "direct", "pages"]
EXTRA = ["carry", "limit"]
RUST = ("bomalloc", "bomalloc-core")
TAG = {"bomalloc": "bo-private-host", "bomalloc-core": "bo-private-core"}


def check_rust():
    for name in RUST:
        a, b = Path("orig") / name, Path("crates") / name

        def contents(root):
            return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}

        assert contents(a) == contents(b)


def generate_private():
    # The previous study edits its working copy of the Rust crates. Run its
    # generator in a separate tree and only copy out the C-side changes.
    staging = Path("generator")
    staging.mkdir(exist_ok=True)
    for folder in ["orig", "benchmarks/experiments/prefix"]:
        if not (staging / folder).is_dir():
            shutil.copytree(folder, staging / folder)
    if not (staging / "crates").is_dir():
        shutil.copytree("orig", staging / "crates")
    for f in Path(".").glob("*.rs.in"):
        shutil.copy2(f, staging / f.name)
    start = Path.cwd()
    try:
        os.chdir(staging)
        apply("bound")
    finally:
        os.chdir(start)
    return staging / "crates"


def direct(files):
    f = files[FFI]
    # Every ordinary prefixed layout is on the page or direct route. Their
    # alignments can agree across the direct boundary without extra padding.
    f = edit(f, "if align == ALIGN && n > SEGMENT / 2 - ALIGN {", "if align == ALIGN {")
    f = edit(
        f,
        "unsafe { describe(user, key(user)).size }",
        """unsafe {
            let k = key(user);
            if k == u8::MAX { Prefix::read(user).size }
            else { bomalloc::test_stride(k) }
        }""",
    )
    f = edit(
        f,
        "    allocate_other(Prefix { size, align }, zero)",
        """    if align == ALIGN && !zero {
        let Some(len) = size.checked_add(ALIGN) else { return null_mut() };
        let Ok(l) = Layout::from_size_align(len,4096) else { return null_mut() };
        return unsafe { Prefix { size, align }.finish(Heap.alloc(l),ALIGN) };
    }
    allocate_other(Prefix { size, align }, zero)""",
    )
    # Stronger alignments cannot have the low twelve bits equal to 16.
    f = edit(
        f,
        "if k == u8::MAX { free_other(user); }",
        """if k == u8::MAX {
            if user.addr() % 4096 == ALIGN {
                let n = Prefix::read(user).size;
                let layout = Layout::from_size_align_unchecked(n+ALIGN,4096);
                Heap.dealloc(user.cast::<u8>().sub(ALIGN),layout);
            } else { free_other(user); }
        }""",
    )
    files[FFI] = f


def pages(files):
    # Alignment lives in the second page key. An in-place 2..32 page
    # transition keeps that page live and can leave its byte unchanged.
    files[SEGMENT] = edit(
        files[SEGMENT],
        """        if index.is_some() {
            keys[i+1].store(4, Ordering::Relaxed);
        }""",
        "",
    )
    files[ARENA] += template("try-pages")
    files[HOST] += template("try-host")
    f = edit(
        files[FFI],
        "        let old = describe(user, k);",
        """        if k != u8::MAX && size > SMALL && size <= 32*4096 {
            let cap = bomalloc::test_stride(k);
            if cap > SMALL {
                if size <= cap && size > cap / 2 {
                    return user;
                }
                if bomalloc::try_pages(user.cast(), cap, size) {
                    return user;
                }
            }
        }
        let old = describe(user, k);""",
    )
    # On a blocked grow the ordinary path below must not retry the directory.
    files[ARENA] = splice(
        files[ARENA],
        "        if from >= CLASSES && to >= CLASSES {",
        "        let q = self.alloc_buffered(new, Some(to))?;",
        "",
    )
    files[FFI] = f


def callback(files, mode):
    files[HOST] = edit(
        files[HOST],
        "    with_local(|local| unsafe { local.release_key(recover(ptr), key) });",
        """    if try_local(|local| unsafe { local.release_key(recover(ptr), key) }).is_none() {
        unsafe { fallback_return(ptr, key) };
    }
}

#[cold]
#[inline(never)]
unsafe fn fallback_return(ptr: *mut u8, key: u8) {
    unsafe { HEAP.local_buffered().release_key(recover(ptr), key) };""",
    )
    if mode == "limit":
        files[CORE] += "\n#[doc(hidden)]\npub const C_BINS: usize = class::BINS;\n"
        files[HOST] += "\n#[doc(hidden)]\npub use bomalloc_core::C_BINS;\n"
        # All valid live keys are in 0..BINS, plus the existing prefix sentinel.
        files[FFI] = edit(
            files[FFI],
            "if k == u8::MAX {\n            if user.addr()",
            "if k as usize >= bomalloc::C_BINS {\n            if user.addr()",
        )


def setup(mode):
    if Path(".git").exists() or not Path("orig", ARENA).is_file():
        raise RuntimeError("Use only in an isolated archive")
    assert mode in MODES + EXTRA
    check_rust()
    if mode != "base":
        src = generate_private()
        files = {n: (src / n).read_text() for n in (ARENA, SEGMENT, HOST, CORE, FFI)}
        if mode != "own":
            direct(files)
        if mode in ["pages", *EXTRA]:
            pages(files)
        if mode in EXTRA:
            callback(files, mode)
        for crate in RUST:
            dest = Path("crates") / TAG[crate]
            shutil.copytree(src / crate / "src", dest / "src", dirs_exist_ok=True)
            manifest = edit(
                (src / crate / "Cargo.toml").read_text(),
                f'name = "{crate}"',
                f'name = "{TAG[crate]}"\npublish = false',
            )
            if crate == "bomalloc":
                manifest = edit(
                    manifest,
                    'path = "../bomalloc-core"',
                    'package = "bo-private-core", path = "../bo-private-core"',
                )
            else:
                manifest = splice(manifest, "[[bench]]", "[features]", "")
            (dest / "Cargo.toml").write_text(manifest + "\n[lib]\ndoctest = false\n")
        for name in (ARENA, SEGMENT, HOST, CORE):
            package, rel = name.split("/", 1)
            (Path("crates") / TAG[package] / rel).write_bytes(files[name].encode())
        (Path("crates") / FFI).write_bytes(files[FFI].encode())
    else:
        shutil.copyfile(Path("orig") / FFI, Path("crates") / FFI)
    mf = Path("bomalloc-ffi/Cargo.toml")
    f = (Path("orig") / mf).read_text()
    if mode != "base":
        f = edit(
            f, 'path = "../bomalloc"', 'package = "bo-private-host", path = "../bo-private-host"'
        )
    (Path("crates") / mf).write_text(f)
    check_rust()


if __name__ == "__main__":
    setup(sys.argv[1])
