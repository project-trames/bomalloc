#![deny(unsafe_op_in_unsafe_fn, missing_docs)]
#![allow(
    clippy::duplicate_mod,
    reason = "each heap needs separate static storage and a distinct TLS key"
)]
//! Hosted allocation with a process-wide arena and thread-local leases.
//!
//! ```
//! use bomalloc::BoGlobalAllocator;
//! #[global_allocator]
//! static GLOBAL: BoGlobalAllocator = BoGlobalAllocator;
//! let v = vec![7_u64; 32];
//! assert_eq!(v[31], 7);
//! ```
//!
//! All instances use the same arena. For explicit limits create an
//! [`Arena`] with [`OsSource`] and keep a [`Local`] per worker instead.

mod host;
mod os;
pub use bomalloc_core::{
    Advice, Arena, BufferedLocal, CachedSource, Local, PageRun, RegionAdvisor, SegmentSource,
};

pub use os::OsSource;
use std::alloc::Layout;
use std::ptr::{NonNull, null_mut};

type Host = host::Host<false>;
mod heap;
pub use heap::BoGlobalAllocator;

#[cfg(feature = "ffi")]
#[doc(hidden)]
pub mod ffi;
