"""Run once at the root of a disposable Windows benchmark tree, with vendored dep/ferroc."""
from pathlib import Path
import mmap,shutil
assert mmap.PAGESIZE == 4096
f=Path('ferroc-win')
shutil.copytree('dep/ferroc', f)
def edit(path,old,new):
    s=path.read_text()
    assert s.count(old)==1
    path.write_bytes(s.replace(old,new).encode())
edit(f/'src/base/mmap.rs','unsafe { libc::sysconf(libc::_SC_PAGESIZE) as usize }','4096')
edit(f/'src/global/thread.rs','pub use libc::{pthread_key_create, pthread_key_delete, pthread_setspecific};','''#[link(name = "winpthread")]
unsafe extern "C" {
    pub fn pthread_key_create(key: *mut u32, dtor: Option<unsafe extern "C" fn(*mut core::ffi::c_void)>) -> i32;
    pub fn pthread_key_delete(key: u32) -> i32;
    pub fn pthread_setspecific(key: u32, data: *const core::ffi::c_void) -> i32;
}''')
p=Path('benchmarks/rust-peers/Cargo.toml')
edit(p,next(l for l in p.read_text().splitlines() if l.startswith('ferroc = ')),'''ferroc = { path = "../../ferroc-win" }
windows-sys = { version = "0.61", features = ["Win32_System_Memory", "Win32_System_ProcessStatus", "Win32_System_Threading"] }''')
