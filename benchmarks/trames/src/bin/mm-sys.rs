#[global_allocator]
static GLOBAL: std::alloc::System = std::alloc::System;

fn main() {
    trames_allocator_trial::run();
}
