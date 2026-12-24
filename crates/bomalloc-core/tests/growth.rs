mod support;

use bomalloc_core::{Arena, CachedSource, SEGMENT_SIZE, SLICE_SIZE, SegmentSource};
use std::alloc::Layout;
use std::ptr::NonNull;
use std::sync::{Mutex, mpsc};
use std::time::Duration;
use support::{Backing, Owned};

const OBJECT: Layout = Layout::new::<[u8; 4096]>();
const N: usize = (SEGMENT_SIZE - SLICE_SIZE) / OBJECT.size();

#[derive(Default)]
struct Observer {
    backing: Backing,
    events: Mutex<Vec<(usize, usize)>>,
    decline: bool,
    pause: Option<(mpsc::Sender<()>, Mutex<mpsc::Receiver<()>>)>,
}

// SAFETY: baseline storage comes from the checked source. Observations
// record numeric identities only. No bytes of either allocation are read.
unsafe impl SegmentSource for &Observer {
    const GROWTH_LIMIT: u8 = 2;

    fn acquire(&self, layout: Layout) -> Option<NonNull<u8>> {
        (&self.backing).acquire(layout)
    }

    unsafe fn release(&self, p: NonNull<u8>, layout: Layout) {
        unsafe { (&self.backing).release(p, layout) }
    }

    unsafe fn advise_growth(&self, previous: NonNull<u8>, fresh: NonNull<u8>) -> bool {
        let a = previous.as_ptr().addr();
        let b = fresh.as_ptr().addr();
        assert_ne!(a, b);
        assert_eq!((a | b) % SEGMENT_SIZE, 0);
        self.events.lock().unwrap().push((a, b));
        if let Some((enter, leave)) = &self.pause {
            enter.send(()).unwrap();
            leave
                .lock()
                .unwrap()
                .recv_timeout(Duration::from_secs(60))
                .unwrap();
        }
        !self.decline
    }
}

#[test]
fn growth_is_bounded_and_declined_hints_do_not_accumulate() {
    for decline in [false, true] {
        let log = Observer {
            decline,
            ..Observer::default()
        };
        let source = CachedSource::<_, 1>::new(&log);
        let arena = Arena::new(&source, 5 * SEGMENT_SIZE);
        let mut local = arena.local();
        let objects: Vec<_> = (0..4 * N + 1)
            .map(|_| local.try_alloc(OBJECT).unwrap())
            .collect();
        let bases: Vec<_> = objects
            .iter()
            .step_by(N)
            .map(|p| p.as_ptr().addr() & !(SEGMENT_SIZE - 1))
            .collect();
        let mut expected: Vec<_> = bases.windows(2).map(|w| (w[0], w[1])).collect();
        if !decline {
            expected.remove(2);
        }
        assert_eq!(*log.events.lock().unwrap(), expected);
        for p in objects {
            unsafe { arena.deallocate(p, OBJECT) };
        }
        local.flush();
        assert_eq!(arena.collect(), 5 * SEGMENT_SIZE);
        assert_eq!(source.reserved(), 0);
    }
}

#[test]
fn tagged_segments_pages_and_failed_growth_skip_observation() {
    let log = Observer::default();
    let arena = Arena::new(&log, 2 * SEGMENT_SIZE);
    let mut local = arena.local();
    local.set_locality(Some(7));
    let batch: Vec<_> = (0..N + 1)
        .map(|_| local.try_alloc(OBJECT).unwrap())
        .collect();
    for p in batch {
        unsafe { arena.deallocate(p, OBJECT) };
    }
    local.set_locality(None);
    assert_eq!(arena.collect(), 2 * SEGMENT_SIZE);
    let batch: Vec<_> = (0..N).map(|_| local.try_alloc(OBJECT).unwrap()).collect();
    let run = arena.try_zeroed_pages(8, 1).unwrap();
    drop(run);
    for p in batch {
        unsafe { arena.deallocate(p, OBJECT) };
    }
    local.flush();
    assert_eq!(arena.collect(), 2 * SEGMENT_SIZE);

    let tight = Arena::new(&log, SEGMENT_SIZE);
    let mut producer = tight.local();
    let items: Vec<_> = (0..N)
        .map(|_| producer.try_alloc(OBJECT).unwrap())
        .collect();
    assert!(producer.try_alloc(OBJECT).is_none());
    for p in items {
        unsafe { tight.deallocate(p, OBJECT) };
    }
    // The failed attempt cannot retain the old lease across the retry.
    assert_eq!(tight.collect(), SEGMENT_SIZE);
    assert!(log.events.lock().unwrap().is_empty());
}

#[test]
fn paused_hint_pins_only_the_old_lease_and_no_directory_guard() {
    let (enter, waiting) = mpsc::channel();
    let (resume, leave) = mpsc::channel();
    let log = Observer {
        pause: Some((enter, Mutex::new(leave))),
        ..Observer::default()
    };
    let arena = &Arena::new(&log, 2 * SEGMENT_SIZE);
    let (tx, rx) = mpsc::channel();
    std::thread::scope(|scope| {
        let producer = scope.spawn(move || {
            let mut local = arena.local();
            let batch: Vec<_> = (0..N)
                .map(|_| Owned::new(local.try_alloc(OBJECT).unwrap(), OBJECT))
                .collect();
            tx.send(batch).unwrap();
            Owned::new(local.try_alloc(OBJECT).unwrap(), OBJECT)
        });
        let batch = rx.recv().unwrap();
        waiting.recv_timeout(Duration::from_secs(60)).unwrap();
        for object in batch {
            let (p, l) = object.into_parts();
            unsafe { arena.deallocate(p, l) };
        }
        assert_eq!(arena.collect(), 0);
        // No spare quota. This must come from another slice of the old
        // segment even though its final lease is observing the mapping.
        let reused = arena.try_alloc(OBJECT).unwrap();
        unsafe { arena.deallocate(reused, OBJECT) };
        resume.send(()).unwrap();
        let (next, l) = producer.join().unwrap().into_parts();
        assert_eq!(arena.collect(), SEGMENT_SIZE);
        unsafe { arena.deallocate(next, l) };
        assert_eq!(arena.collect(), SEGMENT_SIZE);
    });
}
