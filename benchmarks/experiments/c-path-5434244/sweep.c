#include "bomalloc.h"
#include <assert.h>
#include <string.h>
int main(void) {
    for (size_t i = 0; i <= 512; i++) {
        unsigned char *p = bo_malloc(i);
        assert(p && (uintptr_t)p % 16 == 0 && bo_malloc_usable_size(p) == i);
        memset(p, 73, i);
        size_t n = 1 + (i * 193) % 529;
        unsigned char *q = bo_realloc(p, n);
        assert(q && bo_malloc_usable_size(q) == n);
        for (size_t k = 0; k < n && k < i; k++)
            assert(q[k] == 73);
        bo_free(q);
        p = bo_calloc(1, i);
        assert(p && bo_malloc_usable_size(p) == i);
        for (size_t k = 0; k < i; k++)
            assert(!p[k]);
        bo_free(p);
        for (size_t a = 16; a <= 4096; a *= 2) {
            void *b = NULL;
            assert(bo_posix_memalign(&b, a, i) == 0 && b && (uintptr_t)b % a == 0);
            assert(bo_malloc_usable_size(b) == i);
            bo_free(b);
        }
    }
    bo_thread_flush();
    bo_collect();
    assert(!bo_reserved_bytes());
}
