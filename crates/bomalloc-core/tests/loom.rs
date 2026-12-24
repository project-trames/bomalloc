//! Exercise the same atomic transitions used in the library. Pointers here
//! are opaque identities. Loom cells track the payload and link accesses.
#![cfg(not(miri))]

use loom::cell::UnsafeCell;
use loom::sync::Arc;
use loom::sync::atomic as atomics;
use loom::sync::atomic::{AtomicPtr, AtomicU64, Ordering::Acquire};
use loom::thread;
use std::ptr::{null_mut, without_provenance_mut as id};

#[path = "../src/protocol.rs"]
mod protocol;

struct Inbox {
    head: AtomicPtr<u8>,
    links: [UnsafeCell<usize>; 2],
}

impl Inbox {
    fn publish(&self, index: usize) {
        protocol::send(&self.head, id(index + 1), |previous| {
            self.links[index].with_mut(|p| unsafe { *p = previous.addr() });
        });
    }

    fn drain(&self, consumed: &mut u8) {
        let mut head = protocol::receive(&self.head).addr();
        while head != 0 {
            let index = head - 1;
            assert_eq!(*consumed & (1 << index), 0);
            *consumed |= 1 << index;
            head = self.links[index].with(|p| unsafe { *p });
        }
    }
}

#[test]
fn two_producers_and_consumer_never_lose_or_duplicate_links() {
    loom::model(|| {
        let inbox = Arc::new(Inbox {
            head: AtomicPtr::new(null_mut()),
            links: [UnsafeCell::new(9), UnsafeCell::new(9)],
        });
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
        let inbox = Arc::new(Inbox {
            head: AtomicPtr::new(null_mut()),
            links: [UnsafeCell::new(9), UnsafeCell::new(9)],
        });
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
                protocol::return_pages(&word, 1 << i);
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
fn returning_the_same_head_address_preserves_a_racing_push() {
    loom::model(|| {
        let inbox = Arc::new(Inbox {
            head: AtomicPtr::new(null_mut()),
            links: [UnsafeCell::new(9), UnsafeCell::new(9)],
        });
        inbox.publish(0);
        let remote = inbox.clone();
        let thread = thread::spawn(move || remote.publish(1));
        let mut first = 0;
        inbox.drain(&mut first);
        assert_ne!(first & 1, 0);
        // Reallocate and release block zero. A delayed producer might
        // still compare against exactly this address.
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
