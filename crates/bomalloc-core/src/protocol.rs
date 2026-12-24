//! Atomic transitions shared verbatim with tests/loom.rs. All non-atomic
//! storage remains with the caller, including the producer's private link.
use super::atomics::{AtomicPtr, AtomicU64, Ordering::*};
use core::ptr::null_mut;

/// Producers only copy the observed head. A failed CAS never gives the
/// producer permission to follow that pointer.
#[inline]
pub(crate) fn send<T>(head: &AtomicPtr<T>, block: *mut T, mut link: impl FnMut(*mut T)) {
    let mut prior = head.load(Relaxed);
    loop {
        link(prior);
        match head.compare_exchange_weak(prior, block, Release, Relaxed) {
            Ok(_) => return,
            Err(actual) => prior = actual,
        }
    }
}

/// Only one consumer can detach a chain. The relaxed read is a hint. A
/// missed publication stays outstanding and can be consumed later.
#[inline]
pub(crate) fn receive<T>(head: &AtomicPtr<T>) -> *mut T {
    if head.load(Relaxed).is_null() {
        null_mut()
    } else {
        head.swap(null_mut(), Acquire)
    }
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
