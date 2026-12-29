"""Windows-only sensitivity check. Constrain this process and its children only."""

import ctypes as ct
import json, random, subprocess, hashlib, os
from pathlib import Path
from ctypes import wintypes as w

K = ct.WinDLL("kernel32", use_last_error=True)
P = ct.c_size_t
K.GetCurrentProcess.restype = w.HANDLE
me = K.GetCurrentProcess()


def check(ok):
    if not ok:
        raise ct.WinError(ct.get_last_error())


get = K.GetSystemCpuSetInformation
get.argtypes = [ct.c_void_p, w.ULONG, ct.POINTER(w.ULONG), w.HANDLE, w.ULONG]
size = w.ULONG()
get(None, 0, ct.byref(size), me, 0)
buf = ct.create_string_buffer(size.value)
check(get(buf, size, ct.byref(size), me, 0))
offset = 0
cpus = []
while offset < size.value:
    length = int.from_bytes(buf.raw[offset : offset + 4], "little")
    assert length >= 20
    if int.from_bytes(buf.raw[offset + 4 : offset + 8], "little") == 0:
        assert buf.raw[offset + 12 : offset + 14] == bytes(2)
        cpus.append(tuple(buf.raw[offset + i] for i in [14, 15, 18]))
    offset += length
K.GetProcessAffinityMask.argtypes = [w.HANDLE, ct.POINTER(P), ct.POINTER(P)]
K.SetProcessAffinityMask.argtypes = [w.HANDLE, P]


def mask():
    current, system = P(), P()
    check(K.GetProcessAffinityMask(me, ct.byref(current), ct.byref(system)))
    return current.value


initial = mask()
high = max(c[2] for c in cpus)
cores = {}
for i, core, level in cpus:
    if level == high and initial & (1 << i):
        cores.setdefault(core, i)
print(cpus, initial, cores, flush=True)
assert len(cores) >= 8 and len({x[2] for x in cpus}) == 2
selected = sum(1 << i for i in list(cores.values())[:8])
paths = [Path("bin/bomalloc-compare.exe"), Path("bin/old/bomalloc-compare.exe")]
env = json.loads(Path("windows/environment.json").read_text())
for p in paths:
    assert hashlib.sha256(p.read_bytes()).hexdigest() == env["hashes"][str(p)]


def main():
    rng = random.Random(5434244)
    cases = [("mixed", 2), ("mixed", 4), ("mixed", 8), ("latency", 4), ("bulk", 4)]
    with open("sensitivity.jsonl", "x") as f:
        print(json.dumps(dict(cpus=cpus, initial=initial, selected=selected)), file=f)
        for r in range(24):
            for c, n in rng.sample(cases, len(cases)):
                pairs = [
                    (mode, a)
                    for mode in ["default", "physical"]
                    for a in ["bo", "old", "rp"]
                ]
                for mode, a in rng.sample(pairs, len(pairs)):
                    target = initial if mode == "default" else selected
                    check(K.SetProcessAffinityMask(me, target))
                    assert mask() == target
                    args = [
                        paths[int(a == "old")],
                        "bo" if a == "old" else a,
                        c,
                        str(n),
                        "4",
                    ]
                    result = json.loads(subprocess.check_output(args, timeout=120))
                    print(
                        json.dumps(dict(key=[c, n, r + 1, mode, a], **result)),
                        file=f,
                        flush=True,
                    )


if __name__ == "__main__":
    try:
        main()
    finally:
        check(K.SetProcessAffinityMask(me, initial))
