import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "benchmarks/experiments/prefix")
import trial  # noqa: E402

w = Path.cwd()
os.environ["CARGO_NET_OFFLINE"] = "true"
if (w / ".git").exists() or not (w / "orig/bomalloc/src/lib.rs").is_file():
    raise RuntimeError("Use a disposable archive with a pristine orig/ copy of crates/")
# As in trial.controls(), all six cases run from the same instrumented executable.
try:
    trial.append(w / "crates/bomalloc-core/src/arena.rs", trial.template("core"))
    trial.append(
        w / "crates/bomalloc-core/src/lib.rs", "\n#[doc(hidden)]\npub use arena::layout_key;\n"
    )
    trial.append(
        w / "crates/bomalloc/src/lib.rs",
        trial.template("host")
        + """
#[doc(hidden)]
pub struct Context(ThreadCache);
#[doc(hidden)]
pub fn context()->Context{Context(new_cache())}
#[doc(hidden)]
#[inline(always)]
pub unsafe fn diag_take<const M:usize>(ctx:*mut Context,l:Layout)->*mut u8{
    if M==0 { raw(unsafe{&mut *ctx}.0.get_mut().try_alloc(l)) }
    else { raw(unsafe{&*ctx}.0.try_borrow_mut().unwrap().try_alloc(l)) }
}
#[doc(hidden)]
#[inline(always)]
pub unsafe fn diag_put<const M:usize>(ctx:*mut Context,p:*mut u8,l:Layout){
    unsafe{
        if M==0 { (&mut *ctx).0.get_mut().deallocate(recover(p),l) }
        else { (&*ctx).0.try_borrow_mut().unwrap().deallocate(recover(p),l) }
    }
}
""",
    )
    s = trial.template("control")
    s = (
        s.replace(
            'extern "C" fn allocate<const PAD: usize>(n:',
            'extern "C" fn allocate<const PAD: usize>(_: *mut bomalloc::Context,n:',
        )
        .replace(
            "fn free<const PAD: usize>(p:", "fn free<const PAD: usize>(_: *mut bomalloc::Context,p:"
        )
        .replace("fn prefix(n:", "fn prefix(_: *mut bomalloc::Context,n:")
        .replace("fn release(p:", "fn release(_: *mut bomalloc::Context,p:")
        .replace("fn slice(p:", "fn slice(_: *mut bomalloc::Context,p:")
    )
    s = (
        s.replace(
            "type Pair = (",
            """
extern "C" fn get<const M:usize>(ctx:*mut bomalloc::Context,n:usize)->*mut u8{
    unsafe{bomalloc::diag_take::<M>(ctx,Layout::from_size_align(n,16).unwrap())}
}
unsafe extern "C" fn put<const M:usize>(ctx:*mut bomalloc::Context,p:*mut u8,n:usize){
    unsafe{bomalloc::diag_put::<M>(ctx,p,Layout::from_size_align(n,16).unwrap())}
}
type Pair = (""",
        )
        .replace("fn(usize) ->", "fn(*mut bomalloc::Context,usize) ->")
        .replace("fn(*mut u8, usize)", "fn(*mut bomalloc::Context,*mut u8, usize)")
    )
    s = (
        s.replace(
            '        "sized" =>',
            '        "ctx" => (get::<0>,put::<0>),\n        "borrow" => (get::<1>,put::<1>),\n        "sized" =>',
        )
        .replace(
            "    let mixed =",
            "    let mut context=bomalloc::context();\n    let ctx=black_box(&raw mut context);\n    let mixed =",
        )
        .replace("alloc(black_box(len))", "alloc(ctx,black_box(len))")
        .replace("free(q, n)", "free(ctx,q, n)")
    )
    orig = trial.compile_bin

    def compile_new(work, prog, name):
        Path("benchmarks/src/bin/control.rs").write_text(s)
        if os.name != "nt":
            orig(work, prog, name)
            return
        # MSVC control needs only bomalloc, not the peer allocator crates.
        root = Path("msvc-control")
        root.mkdir(exist_ok=True)
        (root / "Cargo.toml").write_text("""
[package]
name = "control"
version = "0.1.0"
edition = "2024"
[workspace]
[[bin]]
name = "control"
path = "../benchmarks/src/bin/control.rs"
[dependencies]
bomalloc = { path = "../crates/bomalloc" }
bomalloc-ffi = { path = "../crates/bomalloc-ffi" }
[profile.release]
lto = "thin"
codegen-units = 1
panic = "abort"
""")
        shutil.copyfile("Cargo.lock", root / "Cargo.lock")
        subprocess.run(
            ["cargo", "build", "--offline", "--release", "--manifest-path", root / "Cargo.toml"],
            check=True,
        )
        shutil.copy2(root / "target/release/control.exe", "control.exe")

    trial.compile_bin = compile_new
    trial.controls(w)
finally:
    for p in [
        "bomalloc-core/src/arena.rs",
        "bomalloc-core/src/lib.rs",
        "bomalloc-core/src/segment.rs",
        "bomalloc/src/lib.rs",
    ]:
        shutil.copyfile(Path("orig") / p, Path("crates") / p)
