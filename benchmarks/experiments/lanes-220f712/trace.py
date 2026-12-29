"""Locate the point where a 16-byte user request starts changing class."""

import ctypes as ct
import json
import sys
from pathlib import Path


def probe(mode):
    from build import LIB

    lib = ct.CDLL(str((Path("bin") / mode / LIB).resolve()))
    lib.bo_malloc.argtypes = [ct.c_size_t]
    lib.bo_malloc.restype = ct.c_void_p
    lib.bo_malloc_usable_size.argtypes = [ct.c_void_p]
    lib.bo_malloc_usable_size.restype = ct.c_size_t
    lib.bo_free.argtypes = [ct.c_void_p]
    lib.bo_free.restype = None
    lib.bo_collect.restype = ct.c_size_t
    lib.bo_reserved_bytes.restype = ct.c_size_t
    live = []
    try:
        for i in range(65536):
            p = lib.bo_malloc(16)
            assert p and p % 4096 != 16
            live.append(p)
        assert len(set(live)) == len(live)
        caps = [lib.bo_malloc_usable_size(p) for p in live]
        assert set(caps) <= {16, 32}
        return dict(
            mode=mode,
            first_slice_wide_indices=[i for i, v in enumerate(caps[:2048]) if v == 32]
            if mode != "lane"
            else "all",
            first_2048_wide=caps[:2048].count(32),
            remaining_wide=caps[2048:].count(32),
            total_capacity=sum(caps),
        )
    finally:
        for p in live:
            lib.bo_free(p)
        lib.bo_collect()
        assert lib.bo_reserved_bytes() == 0


if __name__ == "__main__":
    for mode in sys.argv[1:] or ["bound", "lane", "rare", "host", "size"]:
        print(json.dumps(probe(mode)))
