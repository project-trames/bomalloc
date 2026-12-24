//! An active slice has one consumer and arbitrarily many remote producers.
use crate::protocol;
use core::cell::UnsafeCell;
use core::ptr::{self, null_mut};
use core::sync::atomic::AtomicU64;

use crate::SLICE_SIZE;
use crate::class::Class;

// Keep the producer inbox off the consumer's write-intensive line,
// including on CPUs with 128-byte cache lines. All slots still fit
// entirely inside the existing 32 KiB segment header.
#[repr(C)]
pub(crate) struct Slot {
    incoming: AtomicU64,
    state: UnsafeCell<State>,
}

#[repr(align(128))]
pub(crate) struct State {
    class: usize,
    base: *mut u8,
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
            incoming: AtomicU64::new(0),
            state: UnsafeCell::new(State {
                class: 0,
                base: null_mut(),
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

    // SAFETY: the caller owns this nonempty chain of outstanding blocks
    // from one slot. The tail link can be uninitialized. A successful
    // CAS is the last access to the slot or any of the blocks.
    pub unsafe fn publish(slot: *const Self, block: *mut u8, tail: *mut u8, count: u16) {
        // SAFETY: the block keeps the entire segment live through publication.
        let head = unsafe { &(*slot).incoming };
        let offset = (block.addr() % SLICE_SIZE) as u16;
        let chain = protocol::Chain {
            first: offset,
            last: (tail.addr() % SLICE_SIZE) as u16,
            count,
        };
        protocol::send(head, chain, |prior| {
            // SAFETY: every class fits and aligns a pointer. Compute the
            // link from this same allocation, without following the old head.
            let next = prior.map_or(null_mut(), |n| {
                block.map_addr(|a| (a & !(SLICE_SIZE - 1)) + n as usize)
            });
            unsafe { tail.cast::<*mut u8>().write(next) };
        });
    }

    // SAFETY: caller holds exclusive access to the consumer state.
    pub unsafe fn drain(&self) {
        let Some(chain) = protocol::receive(&self.incoming) else {
            return;
        };
        // SAFETY: the acquire exchange transfers every published node and
        // the count. Both offsets name blocks in this same active slice.
        unsafe {
            let state = &mut *self.state.get();
            let tail = state.base.add(chain.last as usize);
            if !state.free.is_null() {
                tail.cast::<*mut u8>().write(state.free);
            }
            state.free = state.base.add(chain.first as usize);
            state.outstanding -= chain.count;
        }
    }
}

impl State {
    // SAFETY: base starts a fresh, exclusively owned SLICE_SIZE region
    // in the segment, at least SLICE_SIZE-aligned.
    pub unsafe fn start(&mut self, class: Class, base: *mut u8) {
        debug_assert!(self.idle());
        self.class = class.index;
        self.base = base;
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
