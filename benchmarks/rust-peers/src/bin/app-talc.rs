#[path = "../heap.rs"]
mod heap;

#[global_allocator]
static HEAP: heap::Heap = heap::new();

fn main() {
    bomalloc_compare::application();
}
