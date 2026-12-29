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

#if DIAG
#define DECLARE(m)                                                                                 \
    void *m##_alloc(size_t);                                                                       \
    void m##_free(void *, size_t)
DECLARE(prefix);
DECLARE(slice);
DECLARE(sized);
DECLARE(pad);
DECLARE(shift);
DECLARE(wide);
static void *(*take)(size_t);
static void (*give)(void *, size_t);
#define PICK(m)                                                                                    \
    if (!strcmp(argv[1], #m)) {                                                                    \
        take = m##_alloc;                                                                          \
        give = m##_free;                                                                           \
    }
#else
#define take bo_malloc
#define give(p, n) bo_free(p)
#endif

typedef struct {
    unsigned char *p;
    size_t n;
} Item;
static Item live[16384];
static const size_t mixed[8] = {16, 25, 40, 65, 120, 512, 1024, 4096};
static const size_t moved[8] = {16, 25, 40, 65, 120, 513, 1025, 4097};
static const size_t pages[8] = {16, 25, 40, 65, 120, 512, 4096, 8192};
static uint32_t rnd(uint32_t x) {
    x ^= x << 13;
    x ^= x >> 17;
    return x ^ (x << 5);
}
static void write_item(Item it) {
    assert(it.p && !((uintptr_t)it.p % 16));
    *(volatile unsigned char *)it.p = 17;
    *(volatile unsigned char *)(it.p + it.n - 1) = 29;
}
static size_t consume(Item it) {
    size_t sum = *(volatile unsigned char *)it.p;
    give(it.p, it.n);
    return sum;
}

static size_t totals[4];
static void *worker(void *arg) {
    size_t id = *(size_t *)arg;
    size_t sum = 0;
    for (size_t i = id; i < 16384; i += 4)
        sum += consume(live[i]);
    totals[id] = sum;
    return NULL;
}

int main(int argc, char **argv) {
    if (argc != 3) return 1;
#if DIAG
    PICK(prefix) PICK(slice) PICK(sized) PICK(pad) PICK(shift) PICK(wide) assert(take && give);
#endif
    const char *name = argv[2];
    uint32_t seed = 1691;
    size_t ops = 2097152, peak = 0;
    uint64_t sum = 0, start = 0;
    int remote = !strcmp(name, "handoff");
    int replay = !strcmp(name, "replay");
    int cold = !strcmp(name, "bare");
    if (remote || !strcmp(name, "batch")) {
        size_t rounds = remote ? 8 : 64;
        ops = rounds * 16384;
        start = now();
        for (size_t r = 0; r < rounds; r++) {
            for (size_t i = 0; i < 16384; i++) {
                size_t n = remote ? mixed[i % 8] : 64;
                Item t = {take(n), n};
                write_item(t);
                live[i] = t;
            }
            size_t bytes = bo_reserved_bytes();
            if (bytes > peak) peak = bytes;
            if (remote) {
                size_t ids[4] = {0, 1, 2, 3};
                pthread_t threads[4];
                for (int j = 0; j < 4; j++)
                    assert(!pthread_create(&threads[j], NULL, worker, &ids[j]));
                for (int j = 0; j < 4; j++) {
                    assert(!pthread_join(threads[j], NULL));
                    sum += totals[j];
                }
            } else {
                for (size_t i = 0; i < 16384; i++)
                    sum += consume(live[i]);
            }
        }
    } else if (replay) {
        for (size_t i = 0; i < 1024; i++) {
            size_t n = mixed[i % 8];
            Item t = {take(n), n};
            live[i] = t;
            write_item(t);
        }
        peak = bo_reserved_bytes();
        start = now();
        for (size_t i = 0; i < ops; i++) {
            seed = rnd(seed);
            Item t = live[seed % 1024];
            write_item(t);
            sum += *(volatile unsigned char *)t.p;
        }
    } else if (!strcmp(name, "hot")) {
        ops = 4194304;
        start = now();
        for (size_t i = 0; i < ops; i++) {
            Item t = {take(64), 64};
            write_item(t);
            sum += consume(t);
        }
#if !DIAG
    } else if (!strcmp(name, "resize")) {
        const size_t next[] = {97, 256, 1024, 4096, 16384, 128};
        ops = 131072;
        start = now();
        for (size_t i = 0; i < ops; i++) {
            Item t = {take(64), 64};
            write_item(t);
            for (int j = 0; j < 6; j++) {
                t.p = bo_realloc(t.p, next[j]);
                assert(t.p && bo_malloc_usable_size(t.p) >= next[j]);
            }
            sum += consume(t);
        }
    } else if (!strcmp(name, "huge") || !strcmp(name, "direct")) {
        size_t n = !strcmp(name, "huge") ? 24u << 20 : (1u << 20) + 1;
        ops = 512;
        start = now();
        for (size_t i = 0; i < ops; i++) {
            Item t = {take(n), n};
            write_item(t);
            sum += consume(t);
        }
#endif
    } else {
        size_t slots = !strcmp(name, "mix16") ? 16 : !strcmp(name, "mix128") ? 128 : 1024;
        const size_t *sizes = !strcmp(name, "moved")   ? moved
                              : !strcmp(name, "pages") ? pages
                                                       : mixed;
        int query = !strcmp(name, "query");
        start = now();
        for (size_t i = 0; i < ops; i++) {
            seed = rnd(seed);
            size_t n = sizes[(seed >> 16) % 8], j = seed % slots;
            Item t = {take(n), n};
            if (!cold) write_item(t);
            if (query) assert(bo_malloc_usable_size(t.p) >= n);
            Item old = live[j];
            live[j] = t;
            if (old.p) {
                if (cold) {
                    give(old.p, old.n);
                    sum += 17;
                } else sum += consume(old);
            }
        }
        peak = bo_reserved_bytes();
        for (size_t i = 0; i < slots; i++) {
            if (cold) {
                give(live[i].p, live[i].n);
                sum += 17;
            } else sum += consume(live[i]);
        }
    }
    uint64_t elapsed = now() - start;
    if (replay)
        for (size_t i = 0; i < 1024; i++)
            give(live[i].p, live[i].n);
    if (!peak) peak = bo_reserved_bytes();
    bo_collect();
    assert(!bo_reserved_bytes() && sum == 17 * ops);
    printf("%zu %llu %llu %zu\n", ops, (unsigned long long)elapsed, (unsigned long long)sum, peak);
}
