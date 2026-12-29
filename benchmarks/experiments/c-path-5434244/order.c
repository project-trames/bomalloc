#define _POSIX_C_SOURCE 200809L
#include "bomalloc.h"
#include <stdlib.h>
#include <time.h>
#include <stdio.h>
#include <stdint.h>
static uint64_t now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}
int main(int argc, char **argv) {
    if (argc != 4) return 1;
    unsigned a = atoi(argv[1]), b = atoi(argv[2]), mode = atoi(argv[3]), x = 1691;
    static uint16_t seq[65536];
    for (unsigned i = 0; i < 65536; i++)
        seq[i] = (mode == 1 ? i % 2 : i / 32768) ? a : b;
    if (mode == 2)
        for (unsigned i = 65535; i > 0; --i) {
            x ^= x << 13;
            x ^= x >> 17;
            x ^= x << 5;
            unsigned j = x % (i + 1), s = seq[j];
            seq[j] = seq[i];
            seq[i] = s;
        }
    unsigned sum = 0;
    uint64_t start = now();
    for (unsigned i = 0; i < 4194304; i++) {
        unsigned n = seq[i & 65535];
        volatile unsigned char *p = bo_malloc(n);
        if (!p) abort();
        p[0] = 17;
        p[n - 1] = 29;
        sum += p[0];
        bo_free((void *)p);
    }
    uint64_t elapsed = now() - start;
    if (sum != 17 * 4194304) abort();
    printf("{\"operations\":4194304,\"elapsed_ns\":%llu,\"checksum\":%u}\n",
           (unsigned long long)elapsed, sum);
}
