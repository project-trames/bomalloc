// The upstream Rust shim also exports sn_malloc, sn_free, etc. No libc override.
#define SNMALLOC_RUST_LIBC_API
#include "snmalloc/override/rust.cc"

extern "C" void sn_collect()
{
  // The idle controller never allocated. Only clean released allocators,
  // without flushing the shared default thread allocator.
  snmalloc::cleanup_unused();
}
