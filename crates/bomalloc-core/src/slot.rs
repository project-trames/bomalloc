//! An active slice has one consumer and arbitrarily many remote producers.
use core::cell::UnsafeCell;
use core::ptr::{self, null_mut};
use core::sync::atomic::{AtomicPtr, Ordering};

use crate::SLICE_SIZE;
use crate::class::Class;

pub(crate) struct Slot {
    incoming: AtomicPtr<u8>,
    state: UnsafeCell<State>,
}

pub(crate) struct State {
    class: usize,
    bump: *mut u8,
    free: *mut u8,
    fresh: u16,
    // Objects in transit and on incoming are still outstanding. Only the
    // consumer subtracts them, after taking the list with Acquire.
    outstanding: u16,
}

impl Slot {
    pub const fn new() -> Self {
        Self {
            incoming: AtomicPtr::new(null_mut()),
            state: UnsafeCell::new(State {
                class: 0,
                bump: null_mut(),
                free: null_mut(),
                fresh: 0,
                outstanding: 0,
            }),
        }
    }

    // SAFETY: only the lease holder, or a directory visitor that observes
    // the lease released, may access the state. Producers never touch it.
    pub unsafe fn state(&self) -> *mut State {
        self.state.get()
    }

    // SAFETY: block belongs to this slot, is outstanding and exclusively
    // owned by the caller. A successful CAS is the last access to the slot.
    pub unsafe fn publish(slot: *const Self, block: *mut u8) {
        // SAFETY: the block keeps the entire segment live through publication.
        let head = unsafe { &(*slot).incoming };
        let mut prior = head.load(Ordering::Relaxed);
        loop {
            // SAFETY: every class fits and aligns a pointer. Prior is copied,
            // never dereferenced. All links are within the same allocation.
            unsafe { block.cast::<*mut u8>().write(prior) };
            match head.compare_exchange_weak(prior, block, Ordering::Release, Ordering::Relaxed) {
                Ok(_) => return,
                Err(actual) => prior = actual,
            }
        }
    }

    // SAFETY: caller holds exclusive access to the consumer state.
    pub unsafe fn drain(&self) {
        if self.incoming.load(Ordering::Relaxed).is_null() {
            return;
        }
        let mut block = self.incoming.swap(null_mut(), Ordering::Acquire);
        // SAFETY: the swap hands over a disjoint chain from the producers.
        let state = unsafe { &mut *self.state.get() };
        while !block.is_null() {
            // SAFETY: each node was initialized before its release CAS.
            let next = unsafe { block.cast::<*mut u8>().read() };
            unsafe { state.put(block) };
            block = next;
        }
    }
}

impl State {
    // SAFETY: base starts a fresh, exclusively owned SLICE_SIZE region
    // in the segment, at least SLICE_SIZE-aligned.
    pub unsafe fn start(&mut self, class: Class, base: *mut u8) {
        debug_assert!(self.idle());
        self.class = class.index;
        self.bump = base;
        self.free = null_mut();
        self.fresh = (SLICE_SIZE / class.stride) as u16;
    }

    pub fn idle(&self) -> bool {
        self.outstanding == 0
    }

    pub fn fits(&self, class: Class) -> bool {
        self.class == class.index && (!self.free.is_null() || self.fresh != 0)
    }

    #[inline]
    pub fn take(&mut self, class: Class) -> *mut u8 {
        debug_assert_eq!(self.class, class.index);
        let block = if !self.free.is_null() {
            let block = self.free;
            // SAFETY: put initialized this link and the consumer owns it.
            self.free = unsafe { block.cast::<*mut u8>().read() };
            block
        } else if self.fresh != 0 {
            let block = self.bump;
            self.fresh -= 1;
            // SAFETY: fresh counts only complete strides within the slice.
            self.bump = unsafe { block.add(class.stride) };
            block
        } else {
            return null_mut();
        };
        self.outstanding += 1;
        block
    }

    // SAFETY: block is a unique outstanding object of this class and slice.
    #[inline]
    pub unsafe fn put(&mut self, block: *mut u8) {
        // SAFETY: every slot has at least 16 bytes and 16-byte alignment.
        unsafe { ptr::write(block.cast::<*mut u8>(), self.free) };
        self.free = block;
        self.outstanding -= 1;
    }
}
