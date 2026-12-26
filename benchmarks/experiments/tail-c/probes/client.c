#define _POSIX_C_SOURCE 200809L
#include "bomalloc.h"
#include <stdio.h>
#include <time.h>
#include <stdlib.h>
#include <stdint.h>

static uint64_t now(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) abort();
    return (uint64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

int main(int argc, char **argv) {
    if (argc != 2 || bo_allocator_abi_version() != BO_ALLOCATOR_ABI_VERSION) return 1;
    size_t fixed = strtoul(argv[1], NULL, 10);
    static const size_t sizes[] = {16,25,40,65,120,512,4096,8192};
    uint8_t *slots[1024] = {0};
    uint32_t seed = 1691;
    size_t count = fixed ? 8000000 : 4194304;
    uint64_t sum = 0, start = now();
    for (size_t i = 0; i < count; ++i) {
        if (!fixed) {
            seed ^= seed << 13;
            seed ^= seed >> 17;
            seed ^= seed << 5;
        }
        size_t n = fixed ? fixed : sizes[(seed >> 16) % 8];
        uint8_t *p = bo_malloc(n);
        if (!p || (uintptr_t)p % 16) abort();
        *(volatile uint8_t *)p = 17;
        *(volatile uint8_t *)(p + n - 1) = 29;
        if (!fixed) {
            size_t j = seed % 1024;
            uint8_t *old = slots[j];
            slots[j] = p;
            if (!old) continue;
            p = old;
        }
        sum += *(volatile uint8_t *)p;
        bo_free(p);
    }
    for (size_t j = 0; j < 1024; ++j) if (slots[j]) {
        sum += *(volatile uint8_t *)slots[j];
        bo_free(slots[j]);
    }
    uint64_t elapsed = now() - start;
    if (sum != count * 17) abort();
    printf("{\"operations\":%zu,\"elapsed_ns\":%llu,\"checksum\":%llu}\n", count,
           (unsigned long long)elapsed, (unsigned long long)sum);
}
