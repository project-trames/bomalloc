use crate::ops::{Alloc, Block, zero};
use std::hint::black_box;
use std::time::Instant;

pub struct Sample {
    pub operations: usize,
    pub latency: Vec<u64>,
}

impl Sample {
    pub fn count(operations: usize) -> Self {
        Self {
            operations,
            latency: Vec::new(),
        }
    }
}

fn next(state: &mut usize) -> usize {
    *state ^= *state << 13;
    *state ^= *state >> 7;
    *state ^= *state << 17;
    *state
}

fn hot(a: impl Alloc, n: usize, size: usize) {
    for _ in 0..n {
        let block = Block::new(a, black_box(size), 16);
        block.touch();
        block.free(a);
    }
}

#[inline(always)]
pub fn mixed_request(state: &mut usize, name: &str) -> (usize, usize) {
    const SIZES: [usize; 32] = [
        8, 16, 24, 32, 32, 32, 40, 48, 56, 64, 64, 64, 80, 96, 112, 128, 144, 160, 192, 256, 320,
        512, 768, 1024, 1536, 2048, 4096, 4097, 8192, 16384, 32768, 65536,
    ];
    let index = next(state) % 1024;
    let value = next(state);
    let size = match name {
        "small-random" => 1 + value % 4096,
        "boundaries" => {
            let power = 4 + (value >> 7) % 12;
            (1usize << power) - 1 + value % 3
        }
        _ => SIZES[value % SIZES.len()],
    };
    (index, size)
}

fn mixed(a: impl Alloc, n: usize, seed: usize, name: &str) -> Sample {
    let sample = name == "latency";
    let mut slots: [Option<Block>; 1024] = std::array::from_fn(|_| None);
    let mut state = seed | 1;
    let mut latency = if sample {
        Vec::with_capacity(n / 32 + 1)
    } else {
        Vec::new()
    };
    for i in 0..n {
        let (index, size) = mixed_request(&mut state, name);
        let timed = sample && i.is_multiple_of(32);
        let start = timed.then(Instant::now);
        if let Some(old) = slots[index].take() {
            old.free(a);
        }
        let block = Block::new(a, size, 16);
        block.touch();
        slots[index] = Some(block);
        if let Some(start) = start {
            latency.push(start.elapsed().as_nanos() as u64);
        }
    }
    for block in slots.into_iter().flatten() {
        block.free(a);
    }
    Sample {
        operations: n,
        latency,
    }
}

pub fn run(a: impl Alloc, name: &str, scale: usize, worker: usize) -> Sample {
    const RESIZES: [usize; 8] = [64, 256, 1024, 4096, 16384, 65536, 8192, 128];
    let count = match name {
        "tiny" | "hot" | "page" => {
            let size = match name {
                "tiny" => 16,
                "hot" => 128,
                _ => 4096,
            };
            let n = 2_000_000 * scale;
            hot(a, n, size);
            n
        }
        "bulk" => {
            let mut live = Vec::with_capacity(4096);
            for _ in 0..128 * scale {
                for _ in 0..4096 {
                    let b = Block::new(a, 64, 16);
                    b.touch();
                    live.push(b);
                }
                while let Some(b) = live.pop() {
                    b.free(a);
                }
            }
            4096 * 128 * scale
        }
        "mixed" | "latency" | "small-random" | "boundaries" => {
            return mixed(a, 131_072 * scale, 123456 + worker * 2, name);
        }
        "medium" | "aligned" => {
            let n = 65_536 * scale;
            let mut slots: [Option<Block>; 128] = std::array::from_fn(|_| None);
            for i in 0..n {
                let slot = &mut slots[i % 128];
                if let Some(b) = slot.take() {
                    b.free(a);
                }
                let (size, align) = if name == "medium" {
                    ([4097, 8192, 16384, 32769, 65536, 131072][i % 6], 16)
                } else {
                    (3000, if i.is_multiple_of(8) { 65536 } else { 4096 })
                };
                let b = Block::new(a, size, align);
                b.touch();
                *slot = Some(b);
            }
            for b in slots.into_iter().flatten() {
                b.free(a);
            }
            n
        }
        "medium-random" => {
            let n = 4096 * scale;
            let mut seed = 3923 + worker;
            let mut live: [Option<Block>; 64] = std::array::from_fn(|_| None);
            for _ in 0..n {
                let slot = &mut live[next(&mut seed) % 64];
                if let Some(prior) = slot.take() {
                    prior.free(a);
                }
                let size = 4097 + next(&mut seed) % ((1 << 20) - 4096);
                let b = Block::new(a, size, 16);
                b.touch();
                *slot = Some(b);
            }
            for block in live.into_iter().flatten() {
                block.free(a);
            }
            n
        }
        "huge" => {
            let n = 12 * scale;
            for i in 0..n {
                let b = Block::new(a, [17, 24, 48][i % 3] << 20, 16);
                b.touch_pages();
                b.free(a);
            }
            n
        }
        "large-random" => {
            let n = 64 * scale;
            let mut seed = 173_u64 as usize + worker;
            let mut live: [Option<Block>; 6] = std::array::from_fn(|_| None);
            for i in 0..n {
                let slot = &mut live[i % 6];
                if let Some(prior) = slot.take() {
                    prior.free(a);
                }
                let size = (1 << 20) + 1 + next(&mut seed) % (11 << 20);
                let b = Block::new(a, size, 16);
                b.touch_pages();
                *slot = Some(b);
            }
            for block in live.into_iter().flatten() {
                block.free(a);
            }
            n
        }
        "large" => {
            let n = 128 * scale;
            for i in 0..n {
                let b = Block::new(a, (2 + i % 3) << 20, 16);
                b.touch_pages();
                b.free(a);
            }
            n
        }
        "zero" => {
            let n = 32_768 * scale;
            for i in 0..n {
                zero(a, [128, 4096, 16384, 65536][i % 4]);
            }
            n
        }
        "resize-8" | "resize-64" | "resize-256" => {
            let width = match name {
                "resize-8" => 8,
                "resize-64" => 64,
                _ => 256,
            };
            let n = 16_384 * scale;
            let mut live = Vec::with_capacity(width);
            for _ in 0..n / width {
                for _ in 0..width {
                    let b = Block::new(a, 48, 16);
                    b.touch();
                    live.push(b);
                }
                for size in RESIZES {
                    for b in &mut live {
                        b.resize(a, size);
                    }
                }
                for b in live.drain(..) {
                    b.free(a);
                }
            }
            n
        }
        "regrow" => {
            let n = 4096 * scale;
            let mut b = Block::new(a, 256 * 1024, 16);
            b.touch();
            for _ in 0..n {
                b.resize(a, 64 * 1024);
                b.resize(a, 256 * 1024);
            }
            b.free(a);
            n
        }
        "resize" => {
            let n = 16_384 * scale;
            for _ in 0..n {
                let mut b = Block::new(a, 48, 16);
                b.touch();
                for size in RESIZES {
                    b.resize(a, size);
                }
                b.free(a);
            }
            n
        }
        _ => panic!("unknown workload {name}"),
    };
    Sample::count(count)
}
