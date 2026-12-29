#define _POSIX_C_SOURCE 200809L
#include "bomalloc.h"
#include <stdlib.h>
#include <stdio.h>
#include <stdint.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
static uint64_t now(void) {
    LARGE_INTEGER t, f;
    if (!QueryPerformanceFrequency(&f) || !QueryPerformanceCounter(&t)) abort();
    return t.QuadPart / f.QuadPart * 1000000000ULL +
           t.QuadPart % f.QuadPart * 1000000000ULL / f.QuadPart;
}
#else
#include <time.h>
static uint64_t now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}
#endif

int main(int argc, char **argv) {
    if (argc != 4) return 1;
    unsigned a = atoi(argv[1]), b = atoi(argv[2]), lag = atoi(argv[3]), x = 1691;
    if (lag > 1024 || a < 2 || b < 2) return 1;
    static uint16_t seq[65536];
    for (unsigned i = 0; i < 65536; i++)
        seq[i] = i / 32768 ? a : b;
    for (unsigned i = 65535; i > 0; --i) {
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        unsigned j = x % (i + 1), s = seq[j];
        seq[j] = seq[i];
        seq[i] = s;
    }
    volatile unsigned char *live[1024] = {0};
    unsigned sum = 0, j = 0;
    uint64_t start = now();
    for (unsigned i = 0; i < 4194304; i++) {
        unsigned n = seq[i & 65535];
        volatile unsigned char *p = bo_malloc(n);
        if (!p) abort();
        p[0] = 17;
        p[n - 1] = 29;
        if (lag) {
            volatile unsigned char *q = live[j];
            live[j] = p;
            if (++j == lag) j = 0;
            if (!q) continue;
            p = q;
        }
        sum += p[0];
        bo_free((void *)p);
    }
    for (unsigned i = 0; i < lag; i++) {
        sum += live[i][0];
        bo_free((void *)live[i]);
    }
    uint64_t elapsed = now() - start;
    if (sum != 17 * 4194304) abort();
    printf("{\"operations\":4194304,\"elapsed_ns\":%llu,\"checksum\":%u}\n",
           (unsigned long long)elapsed, sum);
}
