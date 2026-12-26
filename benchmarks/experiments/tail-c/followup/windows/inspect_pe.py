"""Compare PE executable code from the trial directories and clean DLL builds."""
from pathlib import Path
from hashlib import sha256
from struct import unpack_from
import json


def text_hash(path):
    data = path.read_bytes()
    pe = unpack_from("<I", data, 60)[0]
    assert data[pe:pe + 4] == b"PE\0\0"
    entries = unpack_from("<H", data, pe + 6)[0]
    start = pe + 24 + unpack_from("<H", data, pe + 20)[0]
    for index in range(entries):
        entry = start + index * 40
        if data[entry:entry+8].rstrip(b"\0") == b".text":
            size = unpack_from("<I", data, entry + 8)[0]
            offset = unpack_from("<I", data, entry + 20)[0]
            assert offset + size <= len(data)
            return sha256(data[offset:offset + size]).hexdigest()
    raise ValueError(f"no .text section in {path}")


if __name__ == "__main__":
    hashes = {p.as_posix(): text_hash(p) for p in sorted(Path("bin").glob("*/*"))
              if p.suffix in (".exe", ".dll")}
    print(json.dumps(hashes, indent=2))
    for exe in ("client.exe", "burst.exe", "abi.exe"):
        assert hashes[f"bin/base/{exe}"] == hashes[f"bin/once/{exe}"]
    for name in ("bomalloc-compare.exe", "c-api.exe", "retention.exe", "bomalloc_ffi.dll"):
        group = [v for k, v in hashes.items() if k.endswith("/" + name)]
        assert len(group) == len(set(group)) > 1
    for variant in ("base", "once"):
        dll = Path(f"proof-{variant}/release/bomalloc_ffi.dll")
        assert hashes[f"bin/{variant}/bomalloc_ffi.dll"] == text_hash(dll)
