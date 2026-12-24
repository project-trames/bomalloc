#[global_allocator]
static GLOBAL: bomalloc::BoGlobalAllocator = bomalloc::BoGlobalAllocator;

fn main() {
    trames_allocator_trial::run();
}
