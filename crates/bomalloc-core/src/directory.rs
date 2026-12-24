//! Intrusive chains with one opportunistic visitor per shard. A paused
//! visitor does not prevent pushing a new segment or returning an object.
use core::ptr::{NonNull, null_mut};
use core::sync::atomic::{AtomicBool, AtomicPtr, Ordering};

use crate::protocol;
use crate::segment::{AdviceList, Header, Visit};
use crate::{Advice, SegmentSource};

pub(crate) const SHARDS: usize = 16;

// Visitors to unrelated chains should not invalidate one another.
#[repr(align(128))]
struct Shard {
    head: AtomicPtr<Header>,
    visiting: AtomicBool,
}

struct Guard<'a>(&'a Shard);

impl Shard {
    const fn new() -> Self {
        Self {
            head: AtomicPtr::new(null_mut()),
            visiting: AtomicBool::new(false),
        }
    }

    fn enter(&self) -> Option<Guard<'_>> {
        self.visiting
            .compare_exchange(false, true, Ordering::Acquire, Ordering::Relaxed)
            .ok()
            .map(|_| Guard(self))
    }

    fn push(&self, new: Visit) {
        let base = new.into_base().as_ptr();
        // While next == self visitors skip this unfinished chain. Swap
        // returns the actual predecessor, even if an address was recycled.
        // SAFETY: only this publisher can replace the self link. This is
        // the last access by the publisher without a lease or live object.
        protocol::prepend(&self.head, base, unsafe { &(*base).next });
    }
}

impl Drop for Guard<'_> {
    fn drop(&mut self) {
        self.0.visiting.store(false, Ordering::Release);
    }
}

impl Guard<'_> {
    fn find<T>(&mut self, f: &mut impl FnMut(&mut Visit) -> Option<T>) -> Option<T> {
        let mut current = self.0.head.load(Ordering::Acquire);
        while let Some(base) = NonNull::new(current) {
            #[cfg(feature = "bench-counters")]
            crate::inspect::SCANNED.fetch_add(1, Ordering::Relaxed);
            // SAFETY: we are the sole visitor, hence nobody can unlink.
            let next = unsafe { base.as_ref() }.next.load(Ordering::Acquire);
            if next == current {
                break;
            }
            if let Some(mut visit) = unsafe { Visit::existing(base) } {
                #[cfg(feature = "bench-counters")]
                crate::inspect::VISITS.fetch_add(1, Ordering::Relaxed);
                if let Some(value) = f(&mut visit) {
                    return Some(value);
                }
            }
            current = next;
        }
        None
    }

    fn detach_empty<S: SegmentSource>(&mut self, pending: &mut AdviceList) -> *mut Header {
        let mut retired = null_mut();
        let mut link = &self.0.head;
        let mut current = link.load(Ordering::Acquire);
        while let Some(base) = NonNull::new(current) {
            // SAFETY: nobody else can unlink. The only other possible
            // writer prepends at head, or finishes publishing a self link.
            let next_link = unsafe { &base.as_ref().next };
            let next = next_link.load(Ordering::Acquire);
            if next == current {
                break;
            }
            if let Some(mut visit) = unsafe { Visit::existing(base) } {
                if visit.empty() {
                    if protocol::unlink(link, current, next) {
                        next_link.store(retired, Ordering::Relaxed);
                        retired = current;
                        current = next;
                        continue;
                    }
                    // A concurrent prepend won, so defer this head.
                } else if S::ADVISE {
                    visit.schedule(pending, Advice::Discard);
                }
            }
            link = next_link;
            current = next;
        }
        retired
    }
}

pub(crate) struct Directory([Shard; SHARDS]);

impl Directory {
    pub const fn new() -> Self {
        Self([const { Shard::new() }; SHARDS])
    }

    pub fn find<T>(
        &self,
        hint: &mut usize,
        mut f: impl FnMut(&mut Visit) -> Option<T>,
    ) -> Option<T> {
        #[cfg(feature = "bench-counters")]
        crate::inspect::LOOKUPS.fetch_add(1, Ordering::Relaxed);
        for offset in 0..SHARDS {
            let idx = (*hint + offset) % SHARDS;
            let shard = &self.0[idx];
            if shard.head.load(Ordering::Relaxed).is_null() {
                continue;
            }
            if let Some(mut guard) = shard.enter() {
                if let Some(result) = guard.find(&mut f) {
                    *hint = idx;
                    return Some(result);
                }
            }
        }
        None
    }

    pub fn push(&self, index: usize, new: Visit) {
        self.0[index % SHARDS].push(new);
    }

    pub fn collect<S: SegmentSource>(&self, source: &S, mut release: impl FnMut(NonNull<u8>)) {
        for shard in &self.0 {
            if let Some(mut guard) = shard.enter() {
                let mut pending = AdviceList::new();
                let retired = guard.detach_empty::<S>(&mut pending);
                drop(guard);
                pending.run(source, Advice::Discard);
                // SAFETY: only detached and empty segments are retired.
                unsafe { release_chain(retired, &mut release) };
            }
        }
    }

    pub fn clear(&mut self, mut release: impl FnMut(NonNull<u8>)) {
        for shard in &mut self.0 {
            let chain = core::mem::replace(shard.head.get_mut(), null_mut());
            // SAFETY: the arena is being destroyed with exclusive access.
            unsafe { release_chain(chain, &mut release) };
        }
    }
}

// SAFETY: exclusively owned, fully linked chain.
unsafe fn release_chain(mut head: *mut Header, release: &mut impl FnMut(NonNull<u8>)) {
    while let Some(base) = NonNull::new(head) {
        // SAFETY: read the next link before releasing the current node.
        head = unsafe { base.as_ref() }.next.load(Ordering::Relaxed);
        release(base.cast());
    }
}
