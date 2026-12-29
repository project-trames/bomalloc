#define _POSIX_C_SOURCE 200809L
#include "bomalloc.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include "bo_threads.h"
static uint64_t now(void) {
    LARGE_INTEGER t, f;
    if (!QueryPerformanceFrequency(&f) || !QueryPerformanceCounter(&t)) abort();
    return t.QuadPart / f.QuadPart * 1000000000ULL +
           t.QuadPart % f.QuadPart * 1000000000ULL / f.QuadPart;
}
#else
#include <pthread.h>
#include <time.h>
static uint64_t now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}
#endif

enum { N = 65536, ROUNDS = 8 };
static unsigned char *live[N];
static size_t sizes[N];

// Keep capacity observations off the timed path. The first batch is
// measured from an empty process, followed by seven reuses of the bins.
int main(int argc, char **argv) {
    assert(argc == 3);
    const int base = !strcmp(argv[1], "base"), lane = !strcmp(argv[1], "lane");
    const int sixteen = !strcmp(argv[2], "tiny16"), odd = !strcmp(argv[2], "odd");
    const int mixed = !strcmp(argv[2], "uniform");
    assert(sixteen || odd || mixed);
    const size_t requests[] = {16, 48, 80, 112, 144, 176};
    size_t request = 0, max_reserved = 0, sum = 0, total = 0, first = 0, last = 0;
    uint32_t seed = 1691;
    for (size_t i = 0; i < N; i++) {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        sizes[i] = sixteen ? 16 : (odd ? requests[seed % 6] : 1 + seed % 256);
        request += sizes[i];
    }
    uint64_t elapsed = 0;
    for (size_t r = 0; r < ROUNDS; r++) {
        uint64_t start = now();
        for (size_t i = 0; i < N; i++) {
            unsigned char *p = bo_malloc(sizes[i]);
            assert(p);
            p[0] = 17;
            live[i] = p;
        }
        elapsed += now() - start;
        size_t capacity = 0, reserved = bo_reserved_bytes();
        if (reserved > max_reserved) max_reserved = reserved;
        for (size_t i = 0; i < N; i++) {
            unsigned char *p = live[i];
            assert((uintptr_t)p % 16 == 0);
            if (!base) assert((uintptr_t)p % 4096 != 16);
            if (lane) assert((uintptr_t)p % 32 == 0);
            size_t cap = bo_malloc_usable_size(p);
            assert(cap >= sizes[i]);
            if (base) assert(cap == sizes[i]);
            else
                assert(cap == ((sizes[i] + 15) & ~(size_t)15) ||
                       cap == ((sizes[i] + 31) & ~(size_t)31));
            capacity += cap;
            if (cap > 1) p[cap - 1] = (unsigned char)i;
        }
        total += capacity;
        if (r == 0) first = capacity;
        last = capacity;
        start = now();
        for (size_t i = 0; i < N; i++) {
            size_t j = (i * 25173u) % N;
            unsigned char *p = live[j];
            sum += p[0];
            bo_free(p);
        }
        elapsed += now() - start;
    }
    bo_collect();
    assert(!bo_reserved_bytes() && sum == 17 * ROUNDS * N);
    printf("%d %llu %zu %zu %zu %zu %zu %zu\n", ROUNDS * N, (unsigned long long)elapsed, sum,
           max_reserved, request, first, last, total);
}
