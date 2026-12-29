#include "bomalloc.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static void cycle(size_t n, size_t a, int check_in_place) {
    void *raw = NULL;
    assert(!bo_posix_memalign(&raw, a, n));
    unsigned char *p = raw;
    size_t q = bo_malloc_usable_size(p);
    assert(q >= n);
    memset(p, 81, q);
    uintptr_t before = (uintptr_t)p;
    unsigned char *s = bo_realloc(p, n / 4);
    assert(s && (uintptr_t)s % a == 0 && bo_malloc_usable_size(s) >= n / 4);
    if (check_in_place) assert((uintptr_t)s == before && bo_malloc_usable_size(s) == n / 4);
    unsigned char *t = bo_realloc(s, n);
    assert(t && (uintptr_t)t % a == 0 && bo_malloc_usable_size(t) >= n);
    if (check_in_place) assert((uintptr_t)t == before && bo_malloc_usable_size(t) == n);
    for (size_t i = 0; i < n / 4; ++i)
        assert(t[i] == 81);
    memset(t, 31, n);
    assert(!bo_realloc(t, SIZE_MAX));
    for (size_t i = 0; i < n; i++)
        assert(t[i] == 31);
    bo_free(t);
    bo_collect();
}

int main(void) {
    for (size_t a = 16; a <= 4096; a *= 2)
        cycle(32768, a, INPLACE);
    for (size_t a = 16; a <= 4096; a *= 2)
        cycle(131072, a, INPLACE);
    // Runs grow down from the end. Occupy the upper neighbor first.
    unsigned char *upper = bo_malloc(8192), *p = bo_malloc(8192);
    assert(upper && p);
    memset(upper, 19, 8192);
    memset(p, 29, 8192);
    uintptr_t old = (uintptr_t)p;
    int adjacent = old + 8192 == (uintptr_t)upper;
    unsigned char *q = bo_realloc(p, 16384);
    assert(q);
    if (INPLACE) assert(adjacent && (uintptr_t)q != old);
    for (size_t i = 0; i < 8192; ++i)
        assert(q[i] == 29 && upper[i] == 19);
    bo_free(q);
    bo_free(upper);
    bo_collect();
    // Exhaust at least one slice for every 16-byte request step.
    static unsigned char *blocks[2112];
    for (size_t n = 16; n <= 4608; n += 16) {
        size_t count = 32768 / n + 32;
        for (size_t j = 0; j < count; j++) {
            unsigned char *b = blocks[j] = bo_malloc(n);
            assert(b && bo_malloc_usable_size(b) >= n);
            if (MARKED) assert((uintptr_t)b % 4096 != 16);
            b[0] = (unsigned char)j;
            b[n - 1] = (unsigned char)(j + 1);
        }
        for (size_t j = 0; j < count; j++) {
            assert(blocks[j][0] == (unsigned char)j && blocks[j][n - 1] == (unsigned char)(j + 1));
            bo_free(blocks[j]);
        }
    }
    bo_collect();
    assert(!bo_reserved_bytes());
    size_t sizes[] = {131073,   1048560,  1048561,  1048576,  1048577,
                      16777200, 16777201, 25165824, 67108848, 67108849};
    for (size_t i = 0; i < sizeof sizes / sizeof(size_t); i++) {
        size_t n = sizes[i];
        unsigned char *b = bo_malloc(n);
        assert(b && bo_malloc_usable_size(b) == n);
        if (MARKED) assert((uintptr_t)b % 4096 == 16);
        b[0] = 29;
        b[n - 1] = 31;
        unsigned char *r = bo_realloc(b, n + 257);
        assert(r && bo_malloc_usable_size(r) == n + 257 && r[0] == 29 && r[n - 1] == 31);
        bo_free(r);
    }
    bo_collect();
    assert(!bo_reserved_bytes());
    puts("resize, blocked growth, marker and boundary checks passed");
}
