//! Atomic transitions shared verbatim with tests/loom.rs. All non-atomic
//! storage remains with the caller, including the producer's private link.
use super::atomics::{AtomicPtr, AtomicU8, AtomicU64, Ordering::*};

/// Slice-relative byte offsets fit in 16 bits. A count of zero encodes
/// an empty queue, so offset zero remains available to the first block.
/// Transferring both ends and the count allows a constant-time splice.
#[derive(Clone, Copy)]
pub(crate) struct Chain {
    pub first: u16,
    pub last: u16,
    pub count: u16,
}

impl Chain {
    fn unpack(word: u64) -> Self {
        Self {
            first: word as u16,
            last: (word >> 16) as u16,
            count: (word >> 32) as u16,
        }
    }
    fn pack(self) -> u64 {
        self.first as u64 | ((self.last as u64) << 16) | ((self.count as u64) << 32)
    }
}

#[inline]
pub(crate) fn send(head: &AtomicU64, chain: Chain, mut link: impl FnMut(Option<u16>)) {
    let mut prior = head.load(Relaxed);
    loop {
        let old = Chain::unpack(prior);
        link((prior != 0).then_some(old.first));
        let merged = Chain {
            first: chain.first,
            last: if prior == 0 { chain.last } else { old.last },
            count: old.count + chain.count,
        };
        match head.compare_exchange_weak(prior, merged.pack(), Release, Relaxed) {
            Ok(_) => return,
            Err(actual) => prior = actual,
        }
    }
}

#[inline]
pub(crate) fn receive(head: &AtomicU64) -> Option<Chain> {
    if head.load(Relaxed) == 0 {
        return None;
    }
    Some(Chain::unpack(head.swap(0, Acquire)))
}

/// Only the directory visitor can set a lease. Publication to the next
/// visitor is via the shard guard or initial chain insertion.
#[inline]
pub(crate) fn claim(bits: &AtomicU64, index: usize) {
    bits.fetch_or(1 << index, Relaxed);
}

#[inline]
pub(crate) fn relinquish(bits: &AtomicU64, index: usize) {
    bits.fetch_and(!(1 << index), Release);
}

#[inline]
pub(crate) fn available(bits: &AtomicU64, slabs: u64) -> u64 {
    slabs & !bits.load(Acquire)
}

#[inline]
pub(crate) fn return_pages(word: &AtomicU64, mask: u64) {
    word.fetch_or(mask, Release);
}

#[inline]
pub(crate) fn take_returns(word: &AtomicU64) -> u64 {
    if word.load(Relaxed) == 0 {
        0
    } else {
        word.swap(0, Acquire)
    }
}

/// The publisher owns a self-linked node. Visitors stop at a self link
/// until this store makes the predecessor available.
#[inline]
pub(crate) fn prepend<T>(head: &AtomicPtr<T>, node: *mut T, link: &AtomicPtr<T>) {
    let prior = head.swap(node, AcqRel);
    link.store(prior, Release);
}

/// A prepend may race only at the head. Visitor exclusion orders all
/// removals, so this CAS only checks that the link has not changed.
#[inline]
pub(crate) fn unlink<T>(link: &AtomicPtr<T>, node: *mut T, next: *mut T) -> bool {
    link.compare_exchange(node, next, Relaxed, Relaxed).is_ok()
}

// An elastic region has one visitor. A return during a visit asks the
// current visitor to reap it before leaving. If no visitor exists the
// returning context becomes the visitor. No producer waits for a visitor.
const IDLE: u8 = 0;
const VISITING: u8 = 1;
const REQUESTED: u8 = 2;

pub(crate) fn try_visit(state: &AtomicU8) -> bool {
    state
        .compare_exchange(IDLE, VISITING, Acquire, Relaxed)
        .is_ok()
}

pub(crate) fn request_reap(state: &AtomicU8) -> bool {
    state.swap(REQUESTED, AcqRel) == IDLE
}

// Only the visitor calls this. False releases ownership. True acquires
// every request made before the exchange and retains the visit.
pub(crate) fn reap_again(state: &AtomicU8) -> bool {
    if state
        .compare_exchange(VISITING, IDLE, Release, Relaxed)
        .is_ok()
    {
        false
    } else {
        let prior = state.swap(VISITING, Acquire);
        debug_assert_eq!(prior, REQUESTED);
        true
    }
}
