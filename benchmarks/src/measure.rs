use crate::{memory, ops, traffic};

pub fn measure(a: impl ops::Alloc, allocator: &str, name: &str, threads: usize, scale: usize) {
    assert!(threads > 0 && scale > 0);
    if matches!(
        name,
        "burst"
            | "pinned"
            | "fragmented"
            | "large-live"
            | "idle-workers"
            | "large-wave"
            | "idle-mixed"
    ) {
        memory::measure(a, allocator, name, threads);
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
    let p95 = percentile(95_usize);
    let p99 = percentile(99_usize);
    let p999 = latency
        .get(latency.len() * 999 / 1000)
        .copied()
        .unwrap_or(0);
    println!(
        r#"{{"operations":{count},"elapsed_ns":{nanos},"p50_ns":{p50},"p95_ns":{p95},"p99_ns":{p99},"p999_ns":{p999}}}"#
    );
}
