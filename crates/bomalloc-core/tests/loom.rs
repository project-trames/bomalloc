//! Exercise the same atomic transitions used in the library. Pointers here
//! are opaque identities. Loom cells track the payload accesses.
#![cfg(not(miri))]

use loom::cell::UnsafeCell;
use loom::sync::Arc;
use loom::sync::atomic as atomics;
use loom::sync::atomic::{AtomicPtr, AtomicU64, Ordering::Acquire};
use loom::thread;
use std::ptr::{null_mut, without_provenance_mut as id};

#[path = "../src/protocol.rs"]
mod protocol;

#[test]
fn a_shard_miss_cannot_hide_concurrent_page_returns() {
    use atomics::{AtomicUsize, Ordering::Relaxed};

    loom::model(|| {
        let hint = Arc::new(AtomicUsize::new(0));
        let words = Arc::new([AtomicU64::new(0), AtomicU64::new(0)]);
        let producers = [0, 1].map(|i| {
            let words = words.clone();
            let hint = hint.clone();
            thread::spawn(move || {
                protocol::publish_returns(&words[i], 1);
                protocol::invalidate_pages(&hint);
            })
        });
        let old = protocol::arm_pages(&hint);
        // In this model both bits are required for the requested run.
        if words[0].load(Relaxed) == 0 || words[1].load(Relaxed) == 0 {
            protocol::record_miss(&hint, old, 512 + 16);
        }
        for t in producers {
            t.join().unwrap();
        }
        assert!(hint.load(Relaxed) <= 1);
    });
}

struct Inbox {
    returns: AtomicU64,
    payload: [UnsafeCell<usize>; 4],
}

impl Inbox {
    fn new() -> Self {
        Self {
            returns: AtomicU64::new(0),
            payload: std::array::from_fn(|_| UnsafeCell::new(0)),
        }
    }

    fn publish(&self, index: usize) {
        self.publish_range(index, index);
    }

    fn publish_range(&self, index: usize, last: usize) {
        let mut bits = 0;
        for (i, payload) in self.payload.iter().enumerate().take(last + 1).skip(index) {
            payload.with_mut(|p| unsafe { *p = i + 1 });
            bits |= 1 << i;
        }
        protocol::publish_returns(&self.returns, bits);
    }

    fn drain(&self, consumed: &mut u8) {
        let bits = protocol::take_returns(&self.returns) as u8;
        assert_eq!(bits & *consumed, 0);
        for (i, payload) in self.payload.iter().enumerate() {
            if bits & (1 << i) != 0 {
                payload.with_mut(|p| unsafe {
                    assert_eq!(*p, i + 1);
                    *p = 0;
                });
            }
        }
        *consumed |= bits;
    }
}

#[test]
fn two_producers_and_consumer_never_lose_or_duplicate_bits() {
    loom::model(|| {
        let inbox = Arc::new(Inbox::new());
        let a = inbox.clone();
        let b = inbox.clone();
        let one = thread::spawn(move || a.publish(0));
        let two = thread::spawn(move || b.publish(1));
        let mut consumed = 0;
        inbox.drain(&mut consumed);
        one.join().unwrap();
        two.join().unwrap();
        inbox.drain(&mut consumed);
        assert_eq!(consumed, 3);
    });
}

#[test]
fn lease_handoff_and_final_return_gate_retirement() {
    loom::model(|| {
        let leases = Arc::new(AtomicU64::new(0));
        protocol::claim(&leases, 1);
        let inbox = Arc::new(Inbox::new());
        let count = Arc::new(UnsafeCell::new(0_u8));
        let old_count = count.clone();
        let owner = leases.clone();
        let old = thread::spawn(move || {
            old_count.with_mut(|p| unsafe { *p = 1 });
            protocol::relinquish(&owner, 1);
        });
        let remote = inbox.clone();
        let sender = thread::spawn(move || remote.publish(0));
        let mut retired = false;
        if protocol::available(&leases, 2) == 2 {
            protocol::claim(&leases, 1);
            assert_eq!(count.with(|p| unsafe { *p }), 1);
            let mut consumed = 0;
            inbox.drain(&mut consumed);
            retired = consumed == 1;
            protocol::relinquish(&leases, 1);
        }
        old.join().unwrap();
        sender.join().unwrap();
        assert_eq!(protocol::available(&leases, 2), 2);
        let mut remaining = 0;
        inbox.drain(&mut remaining);
        assert_eq!(remaining + u8::from(retired), 1);
    });
}

#[test]
fn shared_word_returns_order_their_payloads() {
    loom::model(|| {
        let bits = Arc::new(AtomicU64::new(0));
        let data = Arc::new([UnsafeCell::new(0), UnsafeCell::new(0)]);
        let publish = |i: usize| {
            let word = bits.clone();
            let pages = data.clone();
            thread::spawn(move || {
                pages[i].with_mut(|p| unsafe { *p = 7 });
                protocol::publish_returns(&word, 1 << i);
            })
        };
        let a = publish(0);
        let b = publish(1);
        let early = protocol::take_returns(&bits);
        for i in 0..2 {
            if early & (1 << i) != 0 {
                assert_eq!(data[i].with(|p| unsafe { *p }), 7);
            }
        }
        a.join().unwrap();
        b.join().unwrap();
        let late = protocol::take_returns(&bits);
        assert_eq!(early | late, 3);
        assert_eq!(early & late, 0);
    });
}

#[test]
fn prepend_and_unlink_keep_predecessor_reachable_exactly_once() {
    loom::model(|| {
        let head = Arc::new(AtomicPtr::<u8>::new(id(1)));
        let next = Arc::new(AtomicPtr::<u8>::new(id(2)));
        let h = head.clone();
        let n = next.clone();
        let push = thread::spawn(move || protocol::prepend(&h, id(2), &n));
        let observed = head.load(Acquire);
        let detached = if observed.addr() == 1 {
            protocol::unlink(&head, observed, null_mut())
        } else {
            let link = next.load(Acquire);
            link.addr() == 1 && protocol::unlink(&next, link, null_mut())
        };
        push.join().unwrap();
        assert_eq!(head.load(Acquire).addr(), 2);
        assert_eq!(next.load(Acquire).addr(), usize::from(!detached));
    });
}

#[test]
fn reissuing_a_block_preserves_a_racing_return() {
    loom::model(|| {
        let inbox = Arc::new(Inbox::new());
        inbox.publish(0);
        let remote = inbox.clone();
        let thread = thread::spawn(move || remote.publish(1));
        let mut first = 0;
        inbox.drain(&mut first);
        assert_ne!(first & 1, 0);
        // Reissue block zero while the other producer can still return
        // a different bit in this word.
        inbox.publish(0);
        thread.join().unwrap();
        let mut second = 0;
        inbox.drain(&mut second);
        assert_ne!(second & 1, 0);
        assert_eq!((first ^ second) & 2, 2);
    });
}

#[test]
fn dropping_distinct_leases_publishes_both_consumer_states() {
    loom::model(|| {
        let leases = Arc::new(AtomicU64::new(0));
        let states = Arc::new([UnsafeCell::new(0), UnsafeCell::new(0)]);
        let release = |i: usize| {
            protocol::claim(&leases, 1 + i);
            let leases = leases.clone();
            let states = states.clone();
            thread::spawn(move || {
                states[i].with_mut(|ptr| unsafe { *ptr = 1 });
                protocol::relinquish(&leases, 1 + i);
            })
        };
        let a = release(0);
        let b = release(1);
        let available = protocol::available(&leases, 6);
        for i in 0..2 {
            if available & (2 << i) != 0 {
                states[i].with(|ptr| assert_eq!(unsafe { *ptr }, 1));
            }
        }
        a.join().unwrap();
        b.join().unwrap();
        assert_eq!(protocol::available(&leases, 6), 6);
    });
}

#[test]
fn private_masks_publish_as_complete_groups() {
    loom::model(|| {
        let inbox = Arc::new(Inbox::new());
        let a = inbox.clone();
        let b = inbox.clone();
        let one = thread::spawn(move || a.publish_range(0, 1));
        let two = thread::spawn(move || b.publish_range(2, 3));
        let mut consumed = 0;
        inbox.drain(&mut consumed);
        assert!(matches!(consumed, 0 | 3 | 12 | 15));
        one.join().unwrap();
        two.join().unwrap();
        inbox.drain(&mut consumed);
        assert_eq!(consumed, 15);
    });
}

// A final return can either become the visitor or pass the work to a
// running one. The exclusive collector must see every published return.
struct Retirement {
    state: atomics::AtomicU8,
    pending: AtomicU64,
    consumed: UnsafeCell<u64>,
}

impl Retirement {
    fn finish(&self) {
        while protocol::reap_again(&self.state) {
            let returns = protocol::take_returns(&self.pending);
            self.consumed.with_mut(|cell| unsafe {
                assert_eq!(*cell & returns, 0);
                *cell |= returns;
            });
        }
    }

    fn release(&self, bit: u64) {
        protocol::publish_returns(&self.pending, bit);
        if protocol::request_reap(&self.state) {
            self.finish();
        }
    }
}

#[test]
fn final_region_returns_cannot_strand_a_deferred_retirement() {
    loom::model(|| {
        let state = Arc::new(Retirement {
            state: atomics::AtomicU8::new(0),
            pending: AtomicU64::new(0),
            consumed: UnsafeCell::new(0),
        });
        assert!(protocol::try_visit(&state.state));
        let a = state.clone();
        let b = state.clone();
        let first = thread::spawn(move || a.release(1));
        let second = thread::spawn(move || b.release(2));
        state.finish();
        first.join().unwrap();
        second.join().unwrap();
        assert!(protocol::try_visit(&state.state));
        assert_eq!(protocol::take_returns(&state.pending), 0);
        assert_eq!(state.consumed.with(|p| unsafe { *p }), 3);
        state.finish();
    });
}

#[test]
fn retirement_acquires_every_word_before_resetting_a_slice() {
    loom::model(|| {
        let words = Arc::new([AtomicU64::new(0), AtomicU64::new(0)]);
        let data = Arc::new([UnsafeCell::new(0), UnsafeCell::new(0)]);
        let send = |i: usize| {
            let words = words.clone();
            let data = data.clone();
            thread::spawn(move || {
                data[i].with_mut(|p| unsafe { *p = i + 7 });
                protocol::publish_returns(&words[i], 3 << (i * 62));
            })
        };
        let a = send(0);
        let b = send(1);
        let early = protocol::retire_returns(&*words, 4);
        let reuse = || {
            for (i, w) in words.iter().enumerate() {
                assert_eq!(w.load(Acquire), 0);
                data[i].with_mut(|p| unsafe {
                    assert_eq!(*p, i + 7);
                    *p = 0;
                });
            }
        };
        if early {
            reuse();
        }
        a.join().unwrap();
        b.join().unwrap();
        if !early {
            assert!(protocol::retire_returns(&*words, 4));
            reuse();
        }
    });
}
