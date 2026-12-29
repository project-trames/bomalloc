#include "bomalloc.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    enum { COUNT = 256 };
    unsigned char *v[COUNT];
    size_t sizes[] = {63, 64, 65, 4096, 4097, 8192, 131071, 131072, 131073};
    for (unsigned i = 0; i < sizeof sizes / sizeof sizes[0]; i++) {
        size_t n = sizes[i];
        unsigned char *p = bo_malloc(n);
        assert(p);
        size_t cap = bo_malloc_usable_size(p);
        assert(cap >= n);
        memset(p, 73, cap);
        printf("%zu,%zu\n", n, cap);
        bo_free(p);
    }
    bo_collect();
    for (unsigned i = 0; i < COUNT; ++i) {
        v[i] = bo_malloc(131072);
        assert(v[i]);
        v[i][0] = (unsigned char)i;
    }
    size_t before = bo_reserved_bytes(), capacity = 0;
    for (unsigned i = 0; i < COUNT; ++i) {
        v[i] = bo_realloc(v[i], 1);
        assert(v[i] && v[i][0] == (unsigned char)i);
        capacity += bo_malloc_usable_size(v[i]);
    }
    bo_collect();
    printf("before,%zu\nafter,%zu\nusable_sum,%zu\n", before, bo_reserved_bytes(), capacity);
    for (unsigned i = 0; i < COUNT; ++i)
        bo_free(v[i]);
    bo_collect();
    assert(!bo_reserved_bytes());
}
