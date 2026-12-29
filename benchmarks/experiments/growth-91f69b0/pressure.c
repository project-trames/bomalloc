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

static unsigned char *resize_checked(unsigned char *p, size_t n, uint64_t *same) {
    uintptr_t before = (uintptr_t)p;
    unsigned char *q = bo_realloc(p, n);
    assert(q && (uintptr_t)q % 16 == 0);
    *same += before == (uintptr_t)q;
    return q;
}

int main(int argc, char **argv) {
    assert(argc == 2);
    const char *c = argv[1];
    uint64_t sum = 0, same = 0, elapsed = 0;
    size_t ops = 0, bytes = 0, cap = 0;
    if (!strcmp(c, "chain") || !strcmp(c, "climb")) {
        size_t steps = !strcmp(c, "chain") ? 6 : 5;
        size_t seq[] = {97, 256, 1024, 4096, 16384, 128};
        ops = 131072;
        uint64_t start = now();
        for (size_t i = 0; i < ops; i++) {
            unsigned char *p = bo_malloc(64);
            assert(p);
            p[0] = 17;
            p[63] = 29;
            for (size_t j = 0; j < steps; j++)
                p = resize_checked(p, seq[j], &same);
            sum += p[0] + p[63];
            if (i + 1 == ops) cap = bo_malloc_usable_size(p);
            bo_free(p);
        }
        elapsed = now() - start;
    } else if (!strcmp(c, "saw") || !strcmp(c, "large-saw")) {
        size_t n = !strcmp(c, "saw") ? 32768 : 131072;
        ops = n == 32768 ? 32768 : 8192;
        unsigned char *p = bo_malloc(n);
        assert(p);
        p[0] = 17;
        p[n / 4 - 1] = 29;
        uint64_t start = now();
        for (size_t i = 0; i < ops; i++) {
            p = resize_checked(p, n / 4, &same);
            p = resize_checked(p, n, &same);
            sum += p[0] + p[n / 4 - 1];
        }
        elapsed = now() - start;
        cap = bo_malloc_usable_size(p);
        bo_free(p);
    } else {
        size_t mib = 1u << 20;
        size_t n = !strcmp(c, "edge16")   ? 16 * mib - 16
                   : !strcmp(c, "edge64") ? 64 * mib - 16
                   : !strcmp(c, "over64") ? 64 * mib + 1
                   : !strcmp(c, "run")    ? mib + 1
                   : !strcmp(c, "huge24") ? 24 * mib
                                          : 0;
        assert(n);
        ops = (n == mib + 1 || n == 24 * mib) ? 32768 : 256;
        uint64_t start = now();
        for (size_t i = 0; i < ops; i++) {
            unsigned char *p = bo_malloc(n);
            assert(p);
            *(volatile unsigned char *)p = 17;
            *(volatile unsigned char *)(p + n - 1) = 29;
            sum += *(volatile unsigned char *)p + *(volatile unsigned char *)(p + n - 1);
            if (i + 1 == ops) cap = bo_malloc_usable_size(p);
            bo_free(p);
        }
        elapsed = now() - start;
    }
    bytes = bo_reserved_bytes();
    assert(sum == 46 * ops);
    bo_collect();
    assert(!bo_reserved_bytes());
    printf("%zu %llu %llu %zu %llu %zu\n", ops, (unsigned long long)elapsed,
           (unsigned long long)sum, bytes, (unsigned long long)same, cap);
}
