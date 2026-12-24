//! One occupancy bit per 32 KiB slice, with 4 KiB detail for page runs.
//! Only the directory visitor mutates Map. Other threads publish page returns.
use core::sync::atomic::{AtomicU64, Ordering};

use crate::{PAGE_SIZE, SEGMENT_SIZE, SLICE_SIZE};

const PAGES: usize = SEGMENT_SIZE / PAGE_SIZE;
const PER_SLICE: usize = SLICE_SIZE / PAGE_SIZE;
const WORDS: usize = PAGES / 64;
const _: () = assert!(PAGES == 512 && PER_SLICE == 8);

fn parts(mut start: usize, count: usize, mut visit: impl FnMut(usize, u64)) {
    let end = start + count;
    debug_assert!(start >= PER_SLICE && end <= PAGES);
    while start < end {
        let offset = start % 64;
        let n = (end - start).min(64 - offset);
        visit(start / 64, (u64::MAX >> (64 - n)) << offset);
        start += n;
    }
}

pub(crate) struct Returns([AtomicU64; WORDS]);

impl Returns {
    pub const fn new() -> Self {
        Self([const { AtomicU64::new(0) }; WORDS])
    }

    pub fn publish(&self, start: usize, count: usize) {
        parts(start, count, |word, bits| {
            self.0[word].fetch_or(bits, Ordering::Release);
        });
    }
}

pub(crate) struct Map {
    words: [u64; WORDS],
    occupied: u64,
    cursor: u32,
}

impl Map {
    pub fn new() -> Self {
        let mut words = [0; WORDS];
        words[0] = 0xff; // Permanent header in slice zero.
        Self {
            words,
            occupied: 1,
            cursor: 1,
        }
    }

    pub fn empty(&self) -> bool {
        self.occupied == 1
    }

    pub fn take_slice(&mut self) -> Option<usize> {
        let free = !self.occupied;
        if free == 0 {
            return None;
        }
        let idx = (free.rotate_right(self.cursor).trailing_zeros() + self.cursor) & 63;
        self.cursor = (idx + 1) & 63;
        self.occupied |= 1 << idx;
        self.words[idx as usize / 8] |= 0xff << ((idx % 8) * 8);
        Some(idx as usize)
    }

    pub fn release_slice(&mut self, idx: usize) {
        debug_assert!((1..64).contains(&idx));
        self.occupied &= !(1 << idx);
        self.words[idx / 8] &= !(0xff << ((idx % 8) * 8));
    }

    // Search from the high end so slabs growing from the low end retain full
    // slices. Jump below the lowest conflict in each candidate, including
    // when a run crosses a word boundary.
    pub fn take_pages(&mut self, count: usize, align: usize) -> Option<usize> {
        let mut end = PAGES;
        while end >= count + PER_SLICE {
            let start = (end - count) & !(align - 1);
            if start < PER_SLICE {
                return None;
            }
            let mut conflict = None;
            parts(start, count, |word, bits| {
                let used = self.words[word] & bits;
                if used != 0 && conflict.is_none() {
                    conflict = Some(word * 64 + used.trailing_zeros() as usize);
                }
            });
            if let Some(page) = conflict {
                end = page;
                continue;
            }
            parts(start, count, |word, bits| self.words[word] |= bits);
            let first = start / PER_SLICE;
            let last = (start + count - 1) / PER_SLICE;
            self.occupied |= (u64::MAX << first) & (u64::MAX >> (63 - last));
            return Some(start);
        }
        None
    }

    pub fn reap(&mut self, returns: &Returns) {
        for (i, pending) in returns.0.iter().enumerate() {
            if pending.load(Ordering::Relaxed) == 0 {
                continue;
            }
            let bits = pending.swap(0, Ordering::Acquire);
            debug_assert_eq!(self.words[i] & bits, bits);
            self.words[i] &= !bits;
            for byte in 0..8 {
                if self.words[i] & (0xff << (byte * 8)) == 0 {
                    self.occupied &= !(1 << (i * 8 + byte));
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mixed_runs_and_slices_match_reference_occupancy() {
        let mut map = Map::new();
        let returns = Returns::new();
        let mut used = [false; PAGES];
        used[..PER_SLICE].fill(true);
        let mut live = [(0, 0, false); PAGES];
        let mut length = 0;
        let mut seed = 42_u64;
        let mut random = || {
            seed ^= seed << 13;
            seed ^= seed >> 7;
            seed ^= seed << 17;
            seed as usize
        };
        for _ in 0..if cfg!(miri) { 50 } else { 20_000 } {
            if length != 0 && random() % 3 == 0 {
                let index = random() % length;
                let (start, count, slab) = live[index];
                if slab {
                    map.release_slice(start / PER_SLICE);
                } else {
                    returns.publish(start, count);
                    map.reap(&returns);
                }
                used[start..start + count].fill(false);
                length -= 1;
                live[index] = live[length];
            } else {
                let slab = random() % 4 == 0;
                let (count, align) = if slab {
                    (PER_SLICE, PER_SLICE)
                } else {
                    (1 + random() % 256, 1 << (random() % 9))
                };
                let possible = (0..=PAGES - count)
                    .step_by(align)
                    .any(|i| !used[i..i + count].contains(&true));
                let found = if slab {
                    map.take_slice().map(|s| s * PER_SLICE)
                } else {
                    map.take_pages(count, align)
                };
                assert_eq!(possible, found.is_some());
                if let Some(start) = found {
                    assert_eq!(start % align, 0);
                    assert!(!used[start..start + count].contains(&true));
                    used[start..start + count].fill(true);
                    live[length] = (start, count, slab);
                    length += 1;
                }
            }
            assert_eq!(map.empty(), length == 0);
            for (idx, pages) in used.chunks_exact(PER_SLICE).enumerate() {
                assert_eq!(map.occupied & (1 << idx) != 0, pages.contains(&true));
            }
        }
    }
}
