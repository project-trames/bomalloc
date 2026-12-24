"""Exercise the C shared library with threads created before and after loading it."""
from concurrent.futures import ThreadPoolExecutor
from ctypes import CDLL, c_size_t, c_uint32, c_ubyte, c_void_p, memset
from pathlib import Path
import sys
import threading
import time

if sys.platform == "win32":
    from ctypes import WinDLL, WinError, get_last_error, wintypes

    kernel = WinDLL("kernel32", use_last_error=True)
    kernel.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenThread.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL


def attach(path):
    lib = CDLL(str(path.resolve()))
    lib.bo_allocator_abi_version.argtypes = []
    lib.bo_allocator_abi_version.restype = c_uint32
    lib.bo_malloc.argtypes = [c_size_t]
    lib.bo_malloc.restype = c_void_p
    lib.bo_free.argtypes = [c_void_p]
    lib.bo_free.restype = None
    lib.bo_collect.argtypes = []
    lib.bo_collect.restype = c_size_t
    lib.bo_reserved_bytes.argtypes = []
    lib.bo_reserved_bytes.restype = c_size_t
    if lib.bo_allocator_abi_version() != 2:
        raise ValueError("wrong ABI")
    return lib


def exercise(path):
    workers = 8
    ready = threading.Barrier(workers + 1, timeout=30)
    allocated = threading.Barrier(workers, timeout=30)
    loaded = threading.Event()
    blocks = [[] for _ in range(workers)]

    def work(worker, existing):
        if sys.platform == "win32":
            # Only request SYNCHRONIZE on this very worker, while its ID is valid.
            handles[worker] = kernel.OpenThread(0x00100000, False, threading.get_native_id())
            if not handles[worker]:
                raise WinError(get_last_error())
        if existing:
            ready.wait()
            if not loaded.wait(30):
                raise RuntimeError("library load timed out")
        sizes = [1, 16, 129, 4096, 4609, 16384] * 64
        for i, size in enumerate(sizes):
            address = lib.bo_malloc(size)
            if not address or address % 16:
                raise ValueError("null or misaligned block")
            memset(address, (worker + i) & 255, size)
            blocks[worker].append(address)
        allocated.wait()
        source = (worker - 1) % workers
        for i, (address, size) in enumerate(zip(blocks[source], sizes)):
            for offset in (0, size - 1):
                if c_ubyte.from_address(address + offset).value != (source + i) & 255:
                    raise ValueError("handoff data changed")
            lib.bo_free(address)

    # Repeat thread creation to exercise IDs and slots reused by the OS.
    for batch in range(6):
        existing = batch == 0
        handles = [None] * workers
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                threads = [pool.submit(work, w, existing) for w in range(workers)]
                if existing:
                    ready.wait()
                    lib = attach(path)
                    loaded.set()
                for thread in threads:
                    thread.result(timeout=60)
            # Python's worker notification can precede the loader's DLL
            # detach callbacks. Wait for the actual OS thread objects.
            if sys.platform == "win32":
                pending = sum(kernel.WaitForSingleObject(h, 0) == 258 for h in handles)
                if pending:
                    print("Native threads still exiting after pool shutdown", pending)
                for handle in handles:
                    if kernel.WaitForSingleObject(handle, 30_000) != 0:
                        raise RuntimeError("native thread did not exit")
        finally:
            for handle in handles:
                if handle:
                    kernel.CloseHandle(handle)
        # Do not flush worker caches by hand. Thread exit must return leases.
        lib.bo_collect()
        left = lib.bo_reserved_bytes()
        # On POSIX the Python thread can report completion before native
        # TLS destructors run. Allow those releases to become collectible.
        # abi.c checks the immediate post-pthread_join case separately.
        if left and sys.platform != "win32":
            deadline = time.monotonic() + 1
            while left and time.monotonic() < deadline:
                time.sleep(0.005)
                lib.bo_collect()
                left = lib.bo_reserved_bytes()
        if left:
            raise ValueError(f"worker cache survived thread exit with {left} bytes")
        blocks = [[] for _ in range(workers)]
    print("C ABI handoff and teardown passed for existing and new threads")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]))
