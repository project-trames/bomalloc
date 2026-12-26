from pathlib import Path
import sys
src = Path(sys.argv[1])
for name in ('client.c', 'burst.c'):
    body = (src / name).read_text()
    body = body.replace('#define _POSIX_C_SOURCE 200809L\n', '').replace('#include <time.h>', '#define WIN32_LEAN_AND_MEAN\n#include <windows.h>')
    i = body.index('static uint64_t now(')
    j = body.index('int main(', i)
    body = body[:i] + '''static uint64_t now(void) {
    LARGE_INTEGER ticks, freq;
    if (!QueryPerformanceFrequency(&freq) || !QueryPerformanceCounter(&ticks)) abort();
    const uint64_t t = (uint64_t)ticks.QuadPart;
    const uint64_t f = (uint64_t)freq.QuadPart;
    return t / f * 1000000000ULL + t % f * 1000000000ULL / f;
}

''' + body[j:]
    Path(name).write_text(body)

# Only the ABI check needs a Windows thread shim. Timed clients use no shim.
checks = Path(sys.argv[2])
Path("dynamic.py").write_bytes((checks / "dynamic.py").read_bytes())
Path("abi.c").write_text((checks / "abi.c").read_text().replace(
    "#include <pthread.h>", '#include "bo_threads.h"'))
