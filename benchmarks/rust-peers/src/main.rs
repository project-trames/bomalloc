mod heap;
#[path = "../../src/measure.rs"]
mod measure;
#[path = "../../src/memory.rs"]
mod memory;
#[path = "../../src/ops.rs"]
mod ops;
#[path = "../../src/traffic.rs"]
mod traffic;
#[path = "../../src/work.rs"]
mod work;
use measure::measure;
use std::alloc::{GlobalAlloc, Layout};

static HEAP: heap::Heap = heap::new();

#[derive(Clone, Copy)]
struct Talc;

// SAFETY: this handle delegates every operation to the same synchronized heap.
unsafe impl GlobalAlloc for Talc {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        unsafe { HEAP.alloc(layout) }
    }
    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        unsafe { HEAP.alloc_zeroed(layout) }
    }
    unsafe fn dealloc(&self, p: *mut u8, layout: Layout) {
        unsafe { HEAP.dealloc(p, layout) }
    }
    unsafe fn realloc(&self, p: *mut u8, layout: Layout, size: usize) -> *mut u8 {
        unsafe { HEAP.realloc(p, layout, size) }
    }
}

fn trim(name: &str) {
    match name {
        "bo" => {
            bomalloc::BoGlobalAllocator.collect();
        }
        "ferroc" => ferroc::Ferroc.collect(true),
        "talc" => (), // GlobalAllocSource returns unused blocks on free.
        _ => unreachable!(),
    }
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
        "ferroc" => measure(ferroc::Ferroc, allocator, name, threads, scale),
        "talc" => measure(Talc, allocator, name, threads, scale),
        _ => panic!("unknown allocator"),
    }
}
