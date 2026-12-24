"""Build unshipped C metadata variants in a disposable workspace."""
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MODES = ["base", "size", "key", "packed", "split", "fast"]


def template(name):
    return (HERE / (name + ".rs.in")).read_text()


def change(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"experiment needs exactly one occurrence of {old!r}")
    return source.replace(old, new)


def section(source, start, end, value):
    a = source.index(start)
    return change(source, source[a:source.index(end, a)], value)


def codec(original, mode):
    if mode == "base":
        return original
    if mode in ("split", "fast"):
        pop = template("fast")
        if mode == "split":
            # Same probes as fast, without caching the key in the prefix.
            pop = section(pop, "                    let user", "                }",
                          "                    return Prefix { size, align: ALIGN }.finish(raw.as_ptr());\n")
            marker = "    // SAFETY: a live prefix"
            source = change(original, marker, template("split") + marker)
        else:
            source = change(codec(original, "packed"), "    unsafe { Prefix::release(user) }\n",
                            template("push"))
        return change(source, "    allocate(size, ALIGN, false)\n", pop)
    code = """}
#[allow(dead_code)]
enum Mode { Size, Key, Packed }
const MODE: Mode = Mode::""" + mode.capitalize() + ";\n" + template("codec")
    source = section(original, "    // SAFETY: user is an original", "#[inline(always)]", code)
    return section(source, "    // SAFETY: a live prefix", "/// # Safety",
                   "    unsafe { Prefix::release(user) }\n}\n\n")


def append(path, value):
    with path.open("a") as f:
        f.write(value)


def prepare(work):
    for part in ["Cargo.lock", "Cargo.toml", "benchmarks/Cargo.toml", "benchmarks/Cargo.lock",
                 "benchmarks/src", "checks", "include", "crates"]:
        src, dest = ROOT / part, work / part
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dest)
        else:
            shutil.copyfile(src, dest)
    core = work / "crates/bomalloc-core/src"
    append(core / "arena.rs", template("core"))
    append(work / "crates/bomalloc/src/lib.rs", template("host"))
    append(core / "lib.rs", "\n#[doc(hidden)]\npub use arena::layout_key;\n")


def compile_bin(work, program, name):
    subprocess.run(["cargo", "build", "--quiet", "--locked", "--release", "--manifest-path",
                    "benchmarks/Cargo.toml", "--bin", program], cwd=work, check=True)
    shutil.copy2(work / "benchmarks/target/release" / program, work / name)


def build(work):
    ffi = work / "crates/bomalloc-ffi/src/lib.rs"
    original = ffi.read_text()
    for mode in MODES:
        ffi.write_text(codec(original, mode))
        subprocess.run(["sh", "checks/abi.sh"], cwd=work, check=True)
        compile_bin(work, "c-api", mode)
    ffi.write_text(original)
    controls(work)


def controls(work):
    # All four controls share one binary and identical segment geometry.
    # Only this build adds the slice table, initialized before publication.
    core = work / "crates/bomalloc-core/src"
    path = core / "segment.rs"
    atomic = "core::sync::atomic::AtomicU8"
    code = change(path.read_text(), "    leases: AtomicU64,",
                  f"    keys: [{atomic}; 64],\n    leases: AtomicU64,")
    code = change(code, "            let slots = (&raw mut",
                  "            (&raw mut (*p).keys).write("
                  f"[const {{ {atomic}::new(0) }}; 64]);\n            let slots = (&raw mut")
    code = change(code, "                    (*header.slots[idx].state()).start",
                  "                    header.keys[idx].store(class.index as u8, Ordering::Relaxed);\n"
                  "                    (*header.slots[idx].state()).start")
    path.write_text(code + template("slice"))
    append(core / "lib.rs", "\n#[doc(hidden)]\npub use segment::slice_key;\n")
    append(work / "crates/bomalloc/src/lib.rs", """
#[doc(hidden)]
pub unsafe fn release_slice(ptr: *mut u8) {
    unsafe { release_key(ptr, bomalloc_core::slice_key(recover(ptr).as_ptr())) }
}
""")
    shutil.copyfile(HERE / "control.rs.in", work / "benchmarks/src/bin/control.rs")
    compile_bin(work, "control", "control")
