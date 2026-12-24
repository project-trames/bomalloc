//! One sample per process. Never emit durations from instrumented builds.
#![deny(unsafe_op_in_unsafe_fn)]
#[path = "../lab/layout.rs"]
mod layout;
#[cfg(all(target_os = "linux", not(feature = "counts")))]
#[path = "../lab/mapping.rs"]
mod mapping;
#[allow(dead_code)]
#[path = "../ops.rs"]
mod ops;
#[cfg(feature = "counts")]
#[path = "../lab/pins.rs"]
mod pins;
#[path = "../resident.rs"]
mod resident;
#[path = "../lab/retention.rs"]
mod retention;
#[path = "../lab/returns.rs"]
mod returns;
#[path = "../sqlite.rs"]
mod sqlite;

use serde_json::{Value, json};

fn sample(operations: usize, checksum: u64, elapsed: u128) -> Value {
    assert!(operations > 0);
    let mut row =
        json!({"operations":operations,"checksum":checksum,"counts":cfg!(feature="counts")});
    if !cfg!(feature = "counts") {
        row["elapsed_ns"] = json!(elapsed);
    }
    row
}

fn main() {
    let args: Vec<_> = std::env::args().collect();
    assert_eq!(args.len(), 5, "allocator-lab GROUP MODE CASE SCALE");
    let scale = args[4].parse::<usize>().unwrap();
    assert!((1..=16).contains(&scale));
    let row = match args[1].as_str() {
        #[cfg(all(target_os = "linux", not(feature = "counts")))]
        "mapping" => mapping::measure(&args[2], &args[3], scale),
        #[cfg(all(target_os = "linux", not(feature = "counts")))]
        "regions" => mapping::regions(&args[2], &args[3], scale),
        #[cfg(feature = "counts")]
        "pins" => pins::probe(),
        "layout" => layout::run(&args[2], &args[3], scale),
        "roles" | "huge" => retention::run(&args[1], &args[2], &args[3], scale),
        "order" | "line" | "remote" | "packets" => {
            returns::run(&args[1], &args[2], &args[3], scale)
        }
        _ => panic!("unknown group"),
    };
    println!("{row}");
}
