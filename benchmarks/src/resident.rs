#[cfg(target_os = "macos")]
pub fn snapshot() -> (usize, usize) {
    let mut info = std::mem::MaybeUninit::<libc::rusage_info_v0>::uninit();
    // SAFETY: RUSAGE_INFO_V0 selects the layout of the output buffer.
    unsafe {
        let status = libc::proc_pid_rusage(
            libc::getpid(),
            libc::RUSAGE_INFO_V0,
            info.as_mut_ptr().cast(),
        );
        assert_eq!(status, 0);
        let info = info.assume_init();
        (
            info.ri_resident_size as usize,
            info.ri_phys_footprint as usize,
        )
    }
}

#[cfg(target_os = "linux")]
pub fn snapshot() -> (usize, usize) {
    let text = std::fs::read_to_string("/proc/self/statm").unwrap();
    let pages: usize = text.split_whitespace().nth(1).unwrap().parse().unwrap();
    (
        pages * unsafe { libc::sysconf(libc::_SC_PAGESIZE) as usize },
        0,
    )
}
