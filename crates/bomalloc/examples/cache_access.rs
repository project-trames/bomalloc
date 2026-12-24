//! Same work with an explicit lease, a Rust TLS lease and the hosted heap.
//! These are diagnostics only. No time threshold is appropriate on shared CI.
use bomalloc::{Arena, BoGlobalAllocator as Heap, BufferedLocal, OsSource};
use std::alloc::{GlobalAlloc, Layout};
use std::cell::RefCell;
use std::hint::black_box;
use std::ptr::NonNull;
use std::time::Instant;

static ARENA: Arena<OsSource> = Arena::new(OsSource, 16 << 20);
type Lease = BufferedLocal<'static, OsSource>;
thread_local! {
    static CACHE: RefCell<Lease> = const { RefCell::new(ARENA.local_buffered().with_automatic_collection()) };
}

#[inline(always)]
fn layout() -> Layout {
    Layout::from_size_align(black_box(64), 16).unwrap()
}

#[inline(always)]
unsafe fn touch(p: NonNull<u8>, l: Layout) {
    let p = black_box(p.as_ptr());
    // SAFETY: all callers own a non-empty block allocated for l.
    unsafe {
        p.write_volatile(17);
        p.add(l.size() - 1).write_volatile(17);
    }
}

#[inline(never)]
fn explicit(cache: &mut Lease, n: usize) {
    for _ in 0..n {
        let l = layout();
        let p = cache.try_alloc(l).unwrap();
        // SAFETY: this iteration still owns p with its original layout.
        unsafe {
            touch(p, l);
            cache.deallocate(p, l);
        }
    }
}

#[inline(never)]
fn rust_tls(n: usize) {
    for _ in 0..n {
        let l = layout();
        let p = CACHE.with(|cell| cell.borrow_mut().try_alloc(l).unwrap());
        // SAFETY: fresh allocation for l.
        unsafe { touch(p, l) };
        // SAFETY: same arena and layout, no outstanding references to p.
        CACHE.with(|cell| unsafe { cell.borrow_mut().deallocate(p, l) });
    }
}

#[inline(never)]
fn hosted(n: usize) {
    for _ in 0..n {
        let l = layout();
        // SAFETY: non-empty allocation returned once with the same layout.
        unsafe {
            let p = NonNull::new(Heap.alloc(l)).unwrap();
            touch(p, l);
            Heap.dealloc(p.as_ptr(), l);
        }
    }
}

fn main() {
    const N: usize = 1 << 20;
    let mut local = ARENA.local_buffered().with_automatic_collection();
    let mut times = [[0_u128; 9]; 3];
    for round in 0..=times[0].len() {
        for slot in 0..times.len() {
            let index = (slot + round) % times.len();
            let start = Instant::now();
            match index {
                0 => explicit(&mut local, N),
                1 => rust_tls(N),
                _ => hosted(N),
            }
            let nanos = start.elapsed().as_nanos();
            if round > 0 {
                times[index][round - 1] = nanos;
            }
        }
    }
    for (name, mut samples) in ["explicit", "rust_tls", "hosted"].into_iter().zip(times) {
        samples.sort_unstable();
        let median = samples[samples.len() / 2] as f64 / N as f64;
        println!("{name} {median:.2} ns/pair, {N} pairs, sorted totals (ns) {samples:?}");
    }
    CACHE.with(|cell| cell.borrow_mut().flush());
    drop(local);
    ARENA.collect();
    Heap.collect();
    assert_eq!(ARENA.reserved(), 0);
    assert_eq!(Heap.reserved(), 0);
}
