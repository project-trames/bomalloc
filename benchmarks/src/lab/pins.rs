//! Diagnostic lifecycle checks shared by the publication variants.
use bomalloc::{Arena, OsSource};
use bomalloc_core::{SEGMENT_SIZE, inspect};
use serde_json::{Value, json};
use std::alloc::Layout;

fn handover(action: &str) {
    let arena = Arena::new(OsSource, 4 * SEGMENT_SIZE);
    let mut remote = arena.local_batched();
    for (id, n) in [16, 4096, 4608, 2048].into_iter().enumerate() {
        let mut local = arena.local();
        local.set_locality(Some(id as u32));
        let layout = Layout::from_size_align(n, 16).unwrap();
        let ptr = local.try_alloc(layout).unwrap();
        // SAFETY: this producer transfers its only live allocation.
        unsafe { remote.deallocate(ptr, layout) };
    }
    assert_eq!(arena.reserved(), 4 * SEGMENT_SIZE);
    match action {
        "pressure" => {
            let l = Layout::from_size_align(4 * SEGMENT_SIZE, 4096).unwrap();
            let large = remote
                .try_alloc(l)
                .expect("the last pending object must be returned before retry");
            unsafe { arena.deallocate(large, l) };
        }
        "switch" => remote.set_locality(Some(9)),
        "drop" => drop(remote),
        "flush" => remote.flush(),
        _ => unreachable!(),
    }
    arena.collect();
    assert_eq!(arena.reserved(), 0);
}

fn mixed() {
    let arena = Arena::new(OsSource, 4 * SEGMENT_SIZE);
    let mut remote = arena.local_batched();
    let mut groups: Vec<_> = [16, 2048, 4096, 4608]
        .into_iter()
        .enumerate()
        .map(|(i, n)| {
            let mut local = arena.local();
            local.set_locality(Some(i as u32));
            let l = Layout::from_size_align(n, 16).unwrap();
            let items: Vec<_> = (0..64).map(|_| local.try_alloc(l).unwrap()).collect();
            (l, items)
        })
        .collect();
    for _ in 0..64 {
        for (l, items) in &mut groups {
            // SAFETY: each item is removed once with its exact allocation layout.
            unsafe { remote.deallocate(items.pop().unwrap(), *l) };
        }
    }
    remote.flush();
    assert_eq!(arena.collect(), 4 * SEGMENT_SIZE);
}

pub fn probe() -> Value {
    for action in ["pressure", "switch", "drop", "flush"] {
        handover(action);
    }
    mixed();

    // Keep one isolated target cold through 256 fresh words, with exactly
    // fifteen returns per word. Other bits stay live until after inspection.
    let arena = Arena::new(OsSource, 2 * SEGMENT_SIZE);
    let l = Layout::from_size_align(64, 16).unwrap();
    let mut owner = arena.local();
    owner.set_locality(Some(0));
    let cold = owner.try_alloc(l).unwrap();
    owner.set_locality(Some(1));
    let blocks: Vec<_> = (0..256 * 64).map(|_| owner.try_alloc(l).unwrap()).collect();
    assert_eq!(arena.reserved(), 2 * SEGMENT_SIZE);
    let mut remote = arena.local_batched();
    let mut held = Vec::new();
    inspect::reset();
    // SAFETY: all pointers come from this arena and are consumed once.
    unsafe { remote.deallocate(cold, l) };
    let mut remaining = blocks.into_iter();
    for _ in 0..256 {
        let mut word = None;
        for i in 0..64 {
            let p = remaining.next().unwrap();
            let (w, bit) = unsafe { inspect::target(p, l) };
            assert_eq!(w, *word.get_or_insert(w));
            assert_eq!(bit, 1 << i);
            if i < 15 {
                unsafe { remote.deallocate(p, l) };
            } else {
                held.push(p);
            }
        }
    }
    assert!(remaining.next().is_none());
    arena.collect();
    let cold_pinned = arena.reserved() == 2 * SEGMENT_SIZE;
    let mut row = json!({"cold_pinned":cold_pinned,"objects":256*15+1});
    crate::returns::observe(&mut row);
    remote.flush();
    arena.collect();
    assert_eq!(arena.reserved(), SEGMENT_SIZE);
    for p in held {
        unsafe { arena.deallocate(p, l) }
    }
    owner.flush();
    assert_eq!(arena.collect(), SEGMENT_SIZE);
    row
}
