"""Exercise the C shared library with threads created before and after loading it."""
from concurrent.futures import ThreadPoolExecutor
from ctypes import CDLL, c_size_t, c_uint32, c_ubyte, c_void_p, memset
from pathlib import Path
import sys
import threading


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

    for existing in (True, False):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            threads = [pool.submit(work, w, existing) for w in range(workers)]
            if existing:
                ready.wait()
                lib = attach(path)
                loaded.set()
            for thread in threads:
                thread.result(timeout=60)
        # Do not flush worker caches by hand. Thread exit must return leases.
        lib.bo_collect()
        if lib.bo_reserved_bytes():
            raise ValueError("worker cache survived thread exit")
        blocks = [[] for _ in range(workers)]
        print("C ABI handoff and teardown passed for", "existing" if existing else "new", "threads")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]))
