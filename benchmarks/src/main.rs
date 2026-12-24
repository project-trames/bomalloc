mod memory;
mod ops;
mod traffic;
mod work;

fn measure(a: impl ops::Alloc, allocator: &str, name: &str, threads: usize, scale: usize) {
    assert!(threads > 0 && scale > 0);
    if matches!(name, "burst" | "pinned") {
        memory::burst(a, allocator, name == "pinned");
        return;
    }
    if matches!(name, "handoff" | "fanout" | "fanin" | "ring") {
        assert!(threads > 1);
    }
    if name == "churn" {
        assert_eq!(threads, 1);
    }
    let (duration, mut sample) = traffic::measure(a, name, threads, scale);
    let count = sample.operations;
    let nanos = duration.as_nanos();
    sample.latency.sort_unstable();
    let latency = &sample.latency;
    let percentile = |q| {
        if latency.is_empty() {
            0u64
        } else {
            latency[latency.len() * q / 100_usize]
        }
    };
    let p50 = percentile(50_usize);
    let p99 = percentile(99_usize);
    println!("{{\"operations\":{count},\"elapsed_ns\":{nanos},\"p50_ns\":{p50},\"p99_ns\":{p99}}}");
}

fn main() {
    let args: Vec<_> = std::env::args().collect();
    assert_eq!(args.len(), 5, "allocator workload threads scale");
    let allocator = args[1].as_str();
    let threads = args[3].parse().unwrap();
    let scale = args[4].parse().unwrap();
    let name = &args[2];
    match allocator {
        "bo" => measure(bomalloc::BoGlobalAllocator, allocator, name, threads, scale),
        "mi" => measure(mimalloc::MiMalloc, allocator, name, threads, scale),
        "je" => measure(tikv_jemallocator::Jemalloc, allocator, name, threads, scale),
        "sys" => measure(std::alloc::System, allocator, name, threads, scale),
        _ => panic!("unknown allocator: {allocator}"),
    }
}
