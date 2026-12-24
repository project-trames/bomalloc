#[cfg(not(feature = "extended"))]
fn main() {}

#[cfg(feature = "extended")]
fn main() {
    use std::{env, path::PathBuf};
    println!("cargo:rerun-if-env-changed=BOMALLOC_PEERS");
    let root = PathBuf::from(
        env::var_os("BOMALLOC_PEERS")
            .expect("use python3 benchmarks/run.py --extended to prepare upstream sources"),
    );
    println!("cargo:rerun-if-changed={}", root.display());
    println!("cargo:rerun-if-changed=src/sn.cc");
    let mut sn = cc::Build::new();
    sn.cpp(true)
        .std("c++20")
        .define("SNMALLOC_USE_WAIT_ON_ADDRESS", "1")
        .warnings(false)
        .define("NDEBUG", None)
        .flag_if_supported("-fno-exceptions")
        .flag_if_supported("-fno-rtti")
        .include(root.join("snmalloc-0.7.6/src"))
        .file("src/sn.cc");
    if env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("linux")
        && env::var("CARGO_CFG_TARGET_ENV").as_deref() == Ok("gnu")
    {
        sn.define("SNMALLOC_USE_CXX11_THREAD_ATEXIT_DIRECT", None);
    }
    sn.compile("sn_peer");
    cc::Build::new()
        .std("gnu11")
        .warnings(false)
        .define("NDEBUG", None)
        .define("ENABLE_OVERRIDE", "0")
        .file(root.join("rpmalloc-2.0.1/rpmalloc/rpmalloc.c"))
        .compile("rp_peer");
}
