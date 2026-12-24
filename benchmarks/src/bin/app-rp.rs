#[global_allocator]
static GLOBAL: bomalloc_compare::peers::Rp = bomalloc_compare::peers::Rp;

fn main() {
    bomalloc_compare::application();
}
