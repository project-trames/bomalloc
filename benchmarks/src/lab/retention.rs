//! Keep the same workers alive through role changes, an idle spell and reuse.
use crate::{ops::Block, resident::snapshot, returns, sample};
use bomalloc::{Arena, BoGlobalAllocator as Heap, BufferedLocal, OsSource};
use bomalloc_core::SEGMENT_SIZE;
use serde_json::{Value, json};
use std::alloc::Layout;
use std::collections::BTreeSet;
use std::ptr::NonNull;
use std::sync::{Barrier, mpsc};
use std::thread;
use std::time::{Duration, Instant};

const WORKERS: usize = 4;
const FIRST: usize = 256;
const IDLE: Duration = Duration::from_millis(150);

fn point(reserved: usize, live: usize) -> Value {
    let (rss, footprint) = snapshot();
    json!({"reserved":reserved,"live":live,"rss":rss,"footprint":footprint})
}

struct Object(NonNull<u8>, Layout);
// SAFETY: the queue transfers sole ownership. All workers share one arena.
unsafe impl Send for Object {}

fn allocate(local: &mut BufferedLocal<OsSource>, layout: Layout) -> Object {
    let p = local.try_alloc(layout).unwrap();
    // SAFETY: touch the endpoints and the first byte of each logical page.
    unsafe {
        for i in (0..layout.size()).step_by(4096) {
            p.as_ptr().add(i).write_volatile(17);
        }
        p.as_ptr().add(layout.size() - 1).write_volatile(17);
    }
    Object(p, layout)
}

fn shapes(case: &str, scale: usize) -> Vec<Layout> {
    let (count, pattern): (usize, &[usize]) = match case {
        "dense" => (8192, &[64]),
        "mixed" => (1024, &[16, 32, 64, 128, 256, 512, 1024, 2048, 4096, 8192]),
        "sparse" => (4 * 504, &[4096]),
        _ => panic!("unknown profile"),
    };
    (0..count * scale)
        .map(|i| Layout::from_size_align(pattern[i % pattern.len()], 16).unwrap())
        .collect()
}

fn roles(mode: &str, case: &str, scale: usize) -> Value {
    let arena = &Arena::new(OsSource, usize::MAX);
    let gate = &Barrier::new(WORKERS + 1);
    let shapes = &shapes(case, scale);
    let full = shapes.iter().map(Layout::size).sum::<usize>() * (WORKERS / 2);
    let (senders, mut receivers): (Vec<_>, Vec<_>) = (0..WORKERS)
        .map(|_| mpsc::sync_channel::<Vec<Object>>(1))
        .unzip();
    for i in (0..WORKERS).step_by(2) {
        receivers.swap(i, i + 1);
    }
    let (tx, rx) = mpsc::channel();
    let mut points = json!({});
    returns::reset();
    let (elapsed, checksum) = thread::scope(|scope| {
        let mut workers = Vec::new();
        for (id, (out, inbox)) in senders.into_iter().zip(receivers).enumerate() {
            let tx = tx.clone();
            workers.push(scope.spawn(move || {
                let mut local = arena.local_buffered().with_automatic_collection();
                let mark = || {
                    gate.wait();
                    gate.wait();
                };
                mark();
                for round in 0..3 {
                    let producer = id % 2 == round % 2;
                    if producer {
                        let mail = shapes.iter().map(|&l| allocate(&mut local, l)).collect();
                        out.send(mail).unwrap();
                    }
                    mark();
                    if !producer {
                        let mut kept = BTreeSet::new();
                        for Object(p, l) in inbox.recv().unwrap() {
                            // In the sparse stress case offer just the first
                            // block from each segment to the private cache.
                            // Return the rest to the shared arena directly.
                            let sparse =
                                case == "sparse" && !kept.insert(p.as_ptr().addr() / SEGMENT_SIZE);
                            // SAFETY: the packet owns each object exclusively.
                            unsafe {
                                assert_eq!(p.as_ptr().read_volatile(), 17);
                                if sparse {
                                    arena.deallocate(p, l)
                                } else {
                                    local.deallocate(p, l)
                                }
                            }
                        }
                    }
                    mark();
                }
                if matches!(mode, "flush" | "collect") {
                    local.flush();
                }
                let mut segments = BTreeSet::new();
                let (capacity, occupied) = if cfg!(feature = "counts") {
                    local.inspect_bins(|s| {
                        segments.insert(s);
                    })
                } else {
                    (0, 0)
                };
                tx.send((capacity, occupied, segments)).unwrap();
                let mut first = Vec::with_capacity(FIRST);
                mark();
                let start = Instant::now();
                first.extend(shapes[..FIRST].iter().map(|&l| allocate(&mut local, l)));
                let elapsed = start.elapsed().as_nanos();
                let mut sum = 0;
                for Object(p, l) in first {
                    // SAFETY: this worker exclusively holds its resumed batch.
                    unsafe {
                        sum += p.as_ptr().read_volatile() as u64;
                        local.deallocate(p, l);
                    }
                }
                (elapsed, sum)
            }));
        }
        let mut mark = |name: &str, live| {
            gate.wait();
            points[name] = point(arena.reserved(), live);
            gate.wait();
        };
        mark("baseline", 0);
        for (a, b) in [
            ("first", "consumed"),
            ("swapped", "returned"),
            ("again", "freed"),
        ] {
            mark(a, full);
            mark(b, 0);
        }
        gate.wait();
        let mut all = BTreeSet::new();
        let (mut capacity, mut occupied) = (0, 0);
        for _ in 0..WORKERS {
            let (c, u, s) = rx.recv().unwrap();
            capacity += c;
            occupied += u;
            all.extend(s);
        }
        if matches!(mode, "collect" | "arena-only") {
            arena.collect();
        }
        points["parked"] = point(arena.reserved(), 0);
        thread::sleep(IDLE);
        points["idle"] = point(arena.reserved(), 0);
        if cfg!(feature = "counts") {
            points["idle"]["capacity"] = json!(capacity);
            points["idle"]["cached"] = json!(occupied);
            points["idle"]["cache_segments"] = json!(all.len());
        }
        gate.wait();
        workers
            .into_iter()
            .map(|h| h.join().unwrap())
            .fold((0, 0), |(ns, total), (v, sum)| (ns + v, total + sum))
    });
    assert_eq!(checksum, (17 * FIRST * WORKERS) as u64);
    let mut row = sample(FIRST * WORKERS, checksum, elapsed);
    returns::observe(&mut row);
    arena.collect();
    assert_eq!(arena.reserved(), 0);
    points["final"] = point(0, 0);
    row["points"] = points;
    row
}

fn huge(mode: &str, case: &str) -> Value {
    let (count, size) = match case {
        "single-24" => (1, 24),
        "repeat-24" => (2, 24),
        "repeat-48" => (2, 48),
        "growth-24" => (2, 24),
        _ => panic!("unknown burst"),
    };
    let bytes = size << 20;
    let request = || {
        let b = Block::new(Heap, bytes, 16);
        b.touch_pages();
        b.touch();
        b
    };
    let mut points = json!({"baseline":point(Heap.reserved(),0)});
    for i in 0..count {
        let b = request();
        if i + 1 == count {
            points["full"] = point(Heap.reserved(), bytes);
        }
        b.verify();
        b.free(Heap);
    }
    points["freed"] = point(Heap.reserved(), 0);
    if case == "growth-24" {
        let b = Block::new(Heap, 64, 16);
        b.free(Heap);
    }
    match mode {
        "default" => {}
        "flush" => Heap.flush(),
        "collect" => {
            Heap.collect();
        }
        _ => panic!("unknown intervention"),
    }
    points["parked"] = point(Heap.reserved(), 0);
    thread::sleep(IDLE);
    points["idle"] = point(Heap.reserved(), 0);
    let start = Instant::now();
    let b = request();
    let mut row = sample(1, bytes as u64, start.elapsed().as_nanos());
    b.verify();
    b.free(Heap);
    Heap.collect();
    assert_eq!(Heap.reserved(), 0);
    points["final"] = point(0, 0);
    row["points"] = points;
    row
}

pub fn run(group: &str, mode: &str, case: &str, scale: usize) -> Value {
    if group == "roles" {
        roles(mode, case, scale)
    } else {
        huge(mode, case)
    }
}
