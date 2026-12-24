//! Exercise the core without replacing the application's global allocator.
use bomalloc_core::{Arena, SEGMENT_SIZE};
use std::alloc::Layout;
use std::ptr::NonNull;
use std::thread;

mod support;
use support::Host;

// Only this handle crosses the thread boundary. It transfers the unique
// right to read and return the u64 allocation.
struct Message(NonNull<u64>);
// SAFETY: exclusive transfer of an initialized u64 within the arena's life.
unsafe impl Send for Message {}

impl Message {
    fn receive(self, arena: &Arena<Host>) {
        // SAFETY: the scoped sender has relinquished this exact allocation.
        unsafe {
            assert_eq!(self.0.as_ptr().read(), 42);
            arena.deallocate(self.0.cast(), Layout::new::<u64>());
        }
    }
}

fn main() {
    let arena = Arena::new(Host, SEGMENT_SIZE);
    let mut worker = arena.local();
    let ptr = worker
        .try_alloc(Layout::new::<u64>())
        .unwrap()
        .cast::<u64>();
    // SAFETY: ptr is a fresh aligned allocation of one u64.
    unsafe { ptr.as_ptr().write(42) };
    let message = Message(ptr);
    worker.flush();
    thread::scope(|scope| {
        scope.spawn(|| message.receive(&arena));
    });
    assert_eq!(arena.collect(), SEGMENT_SIZE);
    assert_eq!(arena.reserved(), 0);
}
