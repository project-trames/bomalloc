//! Distinguish destination changes, cache line sharing, collection and channels.
use crate::{ops::Block, sample};
use bomalloc::{Arena, BoGlobalAllocator as Heap, Local, OsSource};
use bomalloc_core::{SEGMENT_SIZE, SLICE_SIZE, inspect};
use serde_json::{Value, json};
use std::alloc::Layout;
use std::hint::black_box;
use std::ptr::NonNull;
use std::sync::{Barrier, mpsc};
use std::thread;
use std::time::Instant;

const LANES: usize = 4;
const OBJECT: Layout = Layout::new::<[u128; 4]>();
const PER_SLICE: usize = SLICE_SIZE / OBJECT.size();
const PER_SEGMENT: usize = (SEGMENT_SIZE / SLICE_SIZE - 1) * PER_SLICE;
const _: () = assert!(PER_SLICE == 512 && OBJECT.align() == 16);

pub(super) fn reset() {
    #[cfg(feature = "counts")]
    inspect::reset();
}

pub(super) fn observe(row: &mut Value) {
    #[cfg(feature = "counts")]
    {
        let [
            local,
            pending,
            switches,
            published,
            drained,
            peak,
            reused,
            sweeps,
            released,
        ] = inspect::reset();
        row["counters"] = json!({"local":local,"pending":pending,"switches":switches,
            "published":published,"drained":drained,"peak":peak,"reused":reused,"sweeps":sweeps,"released":released});
    }
    #[cfg(not(feature = "counts"))]
    let _ = row;
}

fn percentile(times: &mut [u128]) -> u128 {
    assert!(times.len() >= 100);
    times.sort_unstable();
    times[(times.len() * 99).div_ceil(100) - 1]
}

struct Owned(NonNull<u8>);
// SAFETY: each block has one owner. All workers use the same live arena.
unsafe impl Send for Owned {}

impl Owned {
    fn issue(local: &mut Local<OsSource>) -> Self {
        let ptr = local.try_alloc(OBJECT).expect("arena exhausted");
        // SAFETY: fresh 64-byte allocation, brought into the working set.
        unsafe { ptr.as_ptr().write_volatile(17) };
        Self(ptr)
    }
    fn target(&self) -> (usize, u64) {
        // SAFETY: inspection does not release or dereference user data.
        unsafe { inspect::target(self.0, OBJECT) }
    }
}

fn shuffle<T>(items: &mut [T]) {
    let mut seed = 0x8b45_9dc1_u64;
    for i in (1..items.len()).rev() {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        items.swap(i, seed as usize % (i + 1));
    }
}

// With packets each wave contains all 4*64 inputs. The pre-generated order
// affects only the consumer. The channel counterfactual uses the same indices.
fn order(per_lane: usize, case: &str) -> Vec<usize> {
    let total = per_lane * LANES;
    if case == "random" {
        let mut ids: Vec<_> = (0..total).collect();
        shuffle(&mut ids);
        return ids;
    }
    let chunk = if case == "linear" {
        per_lane
    } else {
        case.parse().unwrap()
    };
    assert!(chunk > 0 && per_lane.is_multiple_of(chunk));
    let mut ids = Vec::with_capacity(total);
    for i in (0..per_lane).step_by(chunk) {
        for j in 0..LANES {
            let start = j * per_lane + i;
            ids.extend(start..start + chunk);
        }
    }
    ids
}

fn buckets(mut all: Vec<Owned>, lines: bool, case: &str) -> Vec<Vec<Owned>> {
    let n = all.len();
    if !lines {
        let mut blocks: Vec<_> = all.into_iter().map(Some).collect();
        return vec![
            order(n / LANES, case)
                .into_iter()
                .map(|i| blocks[i].take().unwrap())
                .collect(),
        ];
    }
    // Each fully populated slice maps 512 objects to eight consecutive words.
    // Verify both 64 B and 128 B separation using real addresses before timing.
    all.sort_unstable_by_key(Owned::target);
    let mut previous = None;
    for slab in all.as_chunks::<PER_SLICE>().0 {
        let base = slab[0].target().0;
        assert!(base.is_multiple_of(128) && Some(base / 128) != previous);
        for (i, b) in slab.iter().enumerate() {
            assert_eq!(b.target(), (base + 8 * (i / 64), 1 << (i % 64)));
        }
        previous = Some(base / 128);
    }
    let mut blocks: Vec<_> = all.into_iter().map(Some).collect();
    let mut lanes: Vec<Vec<_>> = (0..LANES).map(|_| Vec::with_capacity(n / LANES)).collect();
    // Synchronize only at the start of a 128-object wave. Matching addresses
    // describe intended positions. Scheduler drift within a wave is possible.
    for group in blocks.as_chunks_mut::<{ PER_SLICE * LANES }>().0 {
        for wave in 0..LANES {
            for (worker, lane) in lanes.iter_mut().enumerate() {
                for j in 0..8 {
                    let word = match case {
                        "word" => wave * 8 + j,
                        "adjacent" => wave * 8 + (j ^ worker),
                        "separate" => (wave ^ worker) * 8 + j,
                        _ => panic!("invalid line group"),
                    };
                    for i in 0..16 {
                        lane.push(group[word * 64 + worker * 16 + i].take().unwrap());
                    }
                }
            }
        }
    }
    assert!(blocks.iter().all(Option::is_none));
    lanes
}

// Every measurement fills an exact, fixed-size arena. Reissue through the
// original contexts and check address sets so missed/duplicated returns fail.
fn isolate(mode: &str, case: &str, scale: usize, lines: bool) -> Value {
    let arena = &Arena::new(OsSource, LANES * scale * SEGMENT_SIZE);
    let mut owners = std::array::from_fn::<_, LANES, _>(|_| arena.local());
    let n = PER_SEGMENT * LANES * scale;
    let mut all = Vec::with_capacity(n);
    for local in &mut owners {
        all.extend((0..n / LANES).map(|_| Owned::issue(local)));
    }
    assert_eq!(arena.reserved(), LANES * scale * SEGMENT_SIZE);
    let mut addresses: Vec<_> = all.iter().map(|p| p.0.as_ptr().addr()).collect();
    addresses.sort_unstable();
    assert!(addresses.windows(2).all(|w| w[0] < w[1]));
    let lanes = buckets(all, lines, case);
    let gate = &Barrier::new(lanes.len());
    let batch = if lines { 128 } else { 256 };
    let groups = n / lanes.len() / batch;
    reset();
    let (elapsed, mut times) = thread::scope(|scope| {
        let mut handles = Vec::new();
        for lane in lanes {
            handles.push(scope.spawn(move || {
                let mut local = match mode {
                    "immediate" => arena.local(),
                    "batched" => arena.local_batched(),
                    _ => panic!("unknown publication mode"),
                };
                let mut samples = Vec::with_capacity(groups);
                let mut objects = lane.into_iter();
                let start = Instant::now();
                for i in 0..groups {
                    if lines {
                        gate.wait();
                    }
                    let begin = Instant::now();
                    for Owned(p) in objects.by_ref().take(batch) {
                        // SAFETY: the precomputed permutation consumes each
                        // original allocation once in its own arena.
                        unsafe { local.deallocate(p, OBJECT) };
                    }
                    if i + 1 == groups {
                        local.flush();
                    }
                    samples.push(begin.elapsed().as_nanos());
                }
                let ns = start.elapsed().as_nanos();
                assert!(objects.next().is_none());
                (ns, samples)
            }));
        }
        let mut longest = 0;
        let mut times = vec![0; groups];
        for h in handles {
            let (ns, worker) = h.join().unwrap();
            longest = longest.max(ns);
            for (a, b) in times.iter_mut().zip(worker) {
                *a = (*a).max(b);
            }
        }
        (longest, times)
    });
    let free_ns = if lines { times.iter().sum() } else { elapsed };
    let mut reissued = Vec::with_capacity(n);
    let begin = Instant::now();
    for local in &mut owners {
        reissued.extend((0..n / LANES).map(|_| Owned::issue(local)));
    }
    let refill_ns = begin.elapsed().as_nanos();
    let mut row = sample(n, n as u64, free_ns);
    observe(&mut row);
    if !cfg!(feature = "counts") {
        row["refill_ns"] = json!(refill_ns);
        row["combined_ns"] = json!(free_ns + refill_ns);
        row["wall_ns"] = json!(elapsed);
        row["p99_batch_ns"] = json!(percentile(&mut times));
        row["batch_per_worker"] = json!(batch);
    }
    reissued.sort_unstable_by_key(|p| p.0.as_ptr().addr());
    for (Owned(p), addr) in reissued.into_iter().zip(addresses) {
        assert_eq!(p.as_ptr().addr(), addr);
        // SAFETY: the second allocation is now exclusively owned here.
        unsafe { arena.deallocate(p, OBJECT) };
    }
    drop(owners);
    assert_eq!(arena.collect(), LANES * scale * SEGMENT_SIZE);
    assert_eq!(arena.reserved(), 0);
    row
}

fn remote(mode: &str, case: &str, scale: usize) -> Value {
    let workers: usize = case.parse().unwrap();
    assert!(matches!(workers, 1 | 4));
    let n = 262144 * scale;
    let allocate = || {
        let b = Block::new(Heap, 64, 16);
        b.touch();
        b
    };
    let mut lanes: Vec<Vec<_>> = (0..workers)
        .map(|_| (0..n / workers).map(|_| allocate()).collect())
        .collect();
    let before = Heap.reserved();
    let gate = &Barrier::new(workers + 1);
    reset();
    let mut row = thread::scope(|scope| {
        let mut workers = Vec::new();
        for lane in &mut lanes {
            workers.push(scope.spawn(move || {
                match mode {
                    "default" => {}
                    "deferred" => Heap.set_thread_automatic_collection(false),
                    _ => panic!("unknown collection mode"),
                }
                gate.wait();
                gate.wait();
                for b in lane.drain(..) {
                    b.free(Heap);
                }
                gate.wait();
                gate.wait();
            }));
        }
        gate.wait();
        let begin = Instant::now();
        gate.wait();
        gate.wait();
        let elapsed = begin.elapsed().as_nanos();
        let after = Heap.reserved();
        let mut row = sample(n, n as u64, elapsed);
        row["reserved_before"] = json!(before);
        row["reserved_freed"] = json!(after);
        gate.wait();
        for worker in workers {
            worker.join().unwrap();
        }
        row
    });
    let begin = Instant::now();
    // Reuse the controller's storage. Reallocating the bookkeeping vectors
    // here would include first-touch costs on the system heap.
    for lane in &mut lanes {
        lane.extend((0..n / workers).map(|_| allocate()));
    }
    let refill_ns = begin.elapsed().as_nanos();
    observe(&mut row);
    if !cfg!(feature = "counts") {
        row["refill_ns"] = json!(refill_ns);
        row["combined_ns"] = json!(row["elapsed_ns"].as_u64().unwrap() as u128 + refill_ns);
    }
    for b in lanes.into_iter().flatten() {
        b.free(Heap);
    }
    Heap.collect();
    assert_eq!(Heap.reserved(), 0);
    row
}

pub fn run(group: &str, mode: &str, case: &str, scale: usize) -> Value {
    match group {
        "order" | "line" => isolate(mode, case, scale, group == "line"),
        "remote" => remote(mode, case, scale),
        "packets" => packets(mode, case, scale),
        _ => unreachable!(),
    }
}

struct Packet([*mut u8; 64]);
// SAFETY: the sender disowns all pointers on transfer. For the channel
// control these are opaque, never dereferenced integer tokens.
unsafe impl Send for Packet {}

fn packets(mode: &str, case: &str, scale: usize) -> Value {
    match mode {
        "default" => pipeline::<true>(case, scale, true),
        "deferred" => pipeline::<true>(case, scale, false),
        "channel" => pipeline::<false>(case, scale, false),
        _ => panic!("unknown channel mode"),
    }
}

fn pipeline<const ALLOC: bool>(case: &str, scale: usize, automatic: bool) -> Value {
    use std::alloc::GlobalAlloc;
    let packets = 1024 * scale;
    let n = packets * LANES * 64;
    let indices = order(64, case);
    let mut sorted = indices.clone();
    sorted.sort_unstable();
    assert!(sorted.into_iter().eq(0..LANES * 64));
    let gate = &Barrier::new(LANES + 2);
    let (senders, receivers): (Vec<_>, Vec<_>) =
        (0..LANES).map(|_| mpsc::sync_channel::<Packet>(8)).unzip();
    reset();
    let (elapsed, mut times) = thread::scope(|scope| {
        let mut producers = Vec::new();
        for tx in senders {
            producers.push(scope.spawn(move || {
                gate.wait();
                gate.wait();
                for j in 0..packets {
                    let packet = Packet(std::array::from_fn(|i| {
                        if ALLOC {
                            // SAFETY: fresh allocation and matching packet
                            // indices establish exclusive access.
                            let p = unsafe { Heap.alloc(OBJECT) };
                            assert!(!p.is_null());
                            unsafe {
                                p.write_volatile(17);
                                p.add(63).write_volatile(17);
                            }
                            p
                        } else {
                            std::ptr::without_provenance_mut(black_box(1 + j * 64 + i))
                        }
                    }));
                    tx.send(packet).unwrap();
                }
                gate.wait();
            }));
        }
        let consumer = scope.spawn(move || {
            if ALLOC && !automatic {
                Heap.set_thread_automatic_collection(false);
            }
            let mut times = Vec::with_capacity(packets);
            gate.wait();
            gate.wait();
            for _ in 0..packets {
                let start = Instant::now();
                let group: [Packet; LANES] = std::array::from_fn(|j| receivers[j].recv().unwrap());
                for &index in &indices {
                    let p = black_box(group[index / 64].0[index % 64]);
                    if ALLOC {
                        // SAFETY: indices was checked to be a permutation.
                        // Do not touch this packet slot after deallocation.
                        unsafe { Heap.dealloc(p, OBJECT) };
                    }
                }
                times.push(start.elapsed().as_nanos());
            }
            gate.wait();
            times
        });
        gate.wait();
        let begin = Instant::now();
        gate.wait();
        gate.wait();
        let elapsed = begin.elapsed().as_nanos();
        // Scope completion alone can precede TLS destructors. Join every
        // worker before checking that the arena can retire all segments.
        for producer in producers {
            producer.join().unwrap();
        }
        (elapsed, consumer.join().unwrap())
    });
    let mut row = sample(n, n as u64, elapsed);
    observe(&mut row);
    if !cfg!(feature = "counts") {
        row["p99_batch_ns"] = json!(percentile(&mut times));
        row["batch_per_worker"] = json!(LANES * 64);
    }
    row["reserved_freed"] = json!(Heap.reserved());
    Heap.collect();
    assert_eq!(Heap.reserved(), 0);
    row
}
