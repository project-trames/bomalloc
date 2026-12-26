#define _POSIX_C_SOURCE 200809L
#include "bomalloc.h"
#include <time.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>

static uint64_t now(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) abort();
    return (uint64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

int main(int argc, char **argv) {
    if (argc != 2) return 1;
    size_t size = strtoul(argv[1], NULL, 10);
    size_t count = size == 64 ? 16384 : size == 8192 ? 512 : 16;
    size_t rounds = size == 64 ? 128 : size == 8192 ? 512 : 16384;
    uint8_t *live[16384];
    uint64_t sum = 0, start = now();
    for (size_t r = 0; r < rounds; ++r) {
        for (size_t i = 0; i < count; ++i) {
            uint8_t *p = bo_malloc(size);
            if (!p || (uintptr_t)p % 16) abort();
            p[0] = 17;
            p[size-1] = 29;
            live[i] = p;
        }
        for (size_t i = 0; i < count; ++i) {
            sum += live[i][0] + live[i][size-1];
            bo_free(live[i]);
        }
    }
    uint64_t elapsed = now() - start;
    if (sum != count * rounds * 46) abort();
    printf("%llu %llu\n",(unsigned long long)elapsed,(unsigned long long)sum);
}
