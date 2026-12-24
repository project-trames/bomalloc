#[global_allocator]
static GLOBAL: std::alloc::System = std::alloc::System;

fn main() {
    bomalloc_compare::application();
}
