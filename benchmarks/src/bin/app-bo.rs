#[global_allocator]
static GLOBAL: bomalloc::BoGlobalAllocator = bomalloc::BoGlobalAllocator;

fn main() {
    bomalloc_compare::application();
}
