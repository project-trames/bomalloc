#[global_allocator]
static GLOBAL: ferroc::Ferroc = ferroc::Ferroc;

fn main() {
    bomalloc_compare::application();
}
