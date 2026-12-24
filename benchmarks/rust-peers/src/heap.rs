use talc::{TalcLock, source::GlobalAllocSource};

pub type Heap = TalcLock<spinning_top::RawSpinlock, GlobalAllocSource<std::alloc::System>>;
pub const fn new() -> Heap {
    TalcLock::new(GlobalAllocSource::new(std::alloc::System))
}
