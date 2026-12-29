//! Exercise remote frees, reuse and resize while other threads are still
//! raising alignment hints and collecting empty segments.
use bomalloc_ffi::*;
use std::ffi::c_void;
use std::ptr::null_mut;
use std::sync::mpsc::channel;

struct Block {
    p: *mut c_void,
    cap: usize,
    align: usize,
    tag: u8,
}

// SAFETY: the channel transfers exclusive ownership, including final free.
unsafe impl Send for Block {}

impl Drop for Block {
    fn drop(&mut self) {
        unsafe { bo_free(self.p) }
    }
}

impl Block {
    fn new(size: usize, align: usize, tag: u8) -> Self {
        unsafe {
            let mut p = null_mut();
            if align == 16 {
                p = bo_malloc(size);
            } else {
                assert_eq!(bo_posix_memalign(&mut p, align, size), 0);
            }
            assert!(!p.is_null() && p.addr() % align == 0);
            let cap = bo_malloc_usable_size(p);
            assert!(cap >= size);
            p.cast::<u8>().write_bytes(tag, cap);
            Self { p, cap, align, tag }
        }
    }
    fn check(&self, n: usize) {
        unsafe {
            assert_eq!(bo_malloc_usable_size(self.p), self.cap);
            assert_eq!(self.p.addr() % self.align, 0);
            let p = self.p.cast::<u8>();
            for i in [0, n / 2, n - 1] {
                assert_eq!(p.add(i).read(), self.tag);
            }
        }
    }
    fn resize(&mut self, n: usize) {
        unsafe {
            let p = bo_realloc(self.p, n);
            assert!(!p.is_null());
            let kept = n.min(self.cap);
            self.p = p;
            self.cap = bo_malloc_usable_size(p);
            assert!(self.cap >= n);
            self.check(kept);
            self.tag = self.tag.wrapping_add(1);
            p.cast::<u8>().write_bytes(self.tag, self.cap);
        }
    }
}

#[test]
#[cfg_attr(miri, ignore = "multi-threaded stress")]
fn exchange_live_batches() {
    let batches = std::env::var("BO_STRESS_BATCHES").map_or(256, |s| s.parse::<usize>().unwrap());
    let (send, mut recv) = channel();
    std::thread::scope(|scope| {
        let mut handles = Vec::with_capacity(4);
        let mut last = Some(send);
        for id in 0..4 {
            let (next, rx) = channel();
            let outgoing = if id == 3 { last.take().unwrap() } else { next };
            let incoming = recv;
            recv = rx;
            handles.push(scope.spawn(move || {
                let mut batch: Vec<Option<Block>> = (0..64).map(|_| None).collect();
                let mut x = 1691u32 + id;
                for step in 0..batches {
                    for slot in &mut batch {
                        x ^= x << 13;
                        x ^= x >> 17;
                        x ^= x << 5;
                        let k = x as usize;
                        let n = match k % 256 {
                            0 => 1048560 + (k >> 8) % 2,
                            1..=8 => {
                                [4095, 4096, 4097, 4608, 4609, 131071, 131072, 131073][(k >> 8) % 8]
                            }
                            9..=32 => 1 + (k >> 8) % 16384,
                            _ => 1 + (k >> 8) % 256,
                        };
                        if let Some(block) = slot {
                            block.check(block.cap);
                            if k & 0x10000 != 0 {
                                block.resize(n);
                                continue;
                            }
                        }
                        let align = if k & 0xe0000 == 0 {
                            1 << (4 + (k >> 20) % 13)
                        } else {
                            16
                        };
                        *slot = Some(Block::new(n, align, (k >> 16) as u8));
                    }
                    outgoing.send(batch).unwrap();
                    batch = incoming.recv().unwrap();
                    if step % 17 == 0 {
                        bo_collect();
                    }
                }
                for b in batch.into_iter().flatten() {
                    b.check(b.cap);
                }
            }));
        }
        // Scope completion alone can precede TLS destruction. Wait for each
        // native thread to return its cached blocks before checking totals.
        for handle in handles {
            handle.join().unwrap();
        }
    });
    bo_collect();
    assert_eq!(bo_reserved_bytes(), 0);
}
