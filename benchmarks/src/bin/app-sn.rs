#[global_allocator]
static GLOBAL: bomalloc_compare::peers::Sn = bomalloc_compare::peers::Sn;

fn main() {
    bomalloc_compare::application();
}
