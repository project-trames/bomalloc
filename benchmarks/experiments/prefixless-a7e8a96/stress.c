#include "bomalloc.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include "bo_threads.h"
#else
#include <pthread.h>
#endif

// Only capacity accepts a difference between requested and usable length.
static size_t expected(size_t n, size_t a) {
    if (UNIFIED && a <= 4096 && n <= 131072 && n > 4608 / a * a) return (n + 4095) / 4096 * 4096;
    if (!CAPACITY || a > 4096 || n > 4608 / a * a) return n;
    size_t want = ((n ? n : 1) + a - 1) / a * a;
    size_t step = 16, end = 128;
    while (want > end * 2) {
        step *= 2;
        end *= 2;
    }
    return (want + step - 1) / step * step;
}

static void check(size_t n, size_t a) {
    unsigned char *p = NULL;
    void *raw = NULL;
    assert(bo_posix_memalign(&raw, a, n) == 0);
    p = raw;
    size_t cap = bo_malloc_usable_size(p);
    assert(p && (uintptr_t)p % a == 0 && cap == expected(n, a));
    memset(p, 53, cap);
    assert(!bo_realloc(p, SIZE_MAX));
    assert(bo_malloc_usable_size(p) == cap);
    unsigned char *q = bo_realloc(p, cap + 33);
    assert(q && (uintptr_t)q % a == 0 && bo_malloc_usable_size(q) >= cap + 33);
    for (size_t i = 0; i < cap; i++)
        assert(q[i] == 53);
    memset(q, 91, cap + 33);
    p = bo_realloc(q, 13);
    assert(p && (uintptr_t)p % a == 0 && bo_malloc_usable_size(p) >= 13);
    for (size_t i = 0; i < 13; i++)
        assert(p[i] == 91);
    bo_free(p);
    if (a == 16) {
        p = bo_calloc(1, n);
        assert(p && bo_malloc_usable_size(p) == cap);
        for (size_t i = 0; i < cap; ++i)
            assert(p[i] == 0);
        bo_free(p);
    }
}

enum { N = 8192, T = 4 };
static unsigned char *blocks[N];
static size_t lengths[N];
static unsigned ids[T];

static void *verify(void *id) {
    for (unsigned i = *(unsigned *)id; i < N; i += T) {
        unsigned char *p = blocks[i];
        size_t n = lengths[i];
        assert(bo_malloc_usable_size(p) == n);
        for (size_t j = 0; j < n; ++j)
            assert(p[j] == (unsigned char)i);
        bo_free(p);
    }
    return NULL;
}

int main(void) {
    for (size_t n = 0; n < 4611; ++n)
        check(n, 16);
    const size_t lengths2[] = {0,       1,       63,      127,     257,     4095,   4096,
                               4097,    4608,    4609,    8193,    131071,  131072, 131073,
                               1048559, 1048560, 1048561, 1048576, 1048577, 2097153};
    for (size_t a = 16; a <= 4194304; a *= 2) {
        for (size_t i = 0; i < sizeof(lengths2) / sizeof(size_t); ++i)
            check(lengths2[i], a);
    }
    for (unsigned r = 0; r < 6; r++) {
        for (unsigned i = 0; i < N; i++) {
            size_t n = r % 2 ? 4609 + i % 128 : (i * 91 + r) % 4609;
            unsigned char *p = bo_malloc(n);
            assert(p && bo_malloc_usable_size(p) == expected(n, 16));
            lengths[i] = expected(n, 16);
            memset(p, (unsigned char)i, lengths[i]);
            blocks[i] = p;
        }
        bo_thread_flush();
        pthread_t thr[T];
        for (unsigned i = 0; i < T; ++i) {
            ids[i] = i;
            assert(!pthread_create(&thr[i], NULL, verify, &ids[i]));
        }
        for (unsigned i = 0; i < T; ++i)
            assert(!pthread_join(thr[i], NULL));
    }
    bo_collect();
    assert(!bo_reserved_bytes());
    puts("capacity, resize, alignment, remote, retirement checks passed");
}
