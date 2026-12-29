#include "bomalloc.h"
#include <assert.h>
#include <pthread.h>
#include <string.h>

static void *collect_elsewhere(void *unused) {
    (void)unused;
    bo_collect();
    assert(bo_reserved_bytes() != 0);
    return NULL;
}

static void *consume(void *p) {
    assert(bo_malloc_usable_size(p) >= 8193);
    bo_free(p);
    return NULL;
}

static void resize_across_classes(void) {
    static const size_t lengths[] = {
        16, 4080, 4081, 4096, 4368, 4592, 4593, 8192, 65520, 65521,
        131056, 131057, 65521, 4096, 4095, 17
    };
    unsigned char *p = NULL;
    size_t old = 0;
    for (size_t i = 0; i < sizeof(lengths) / sizeof(lengths[0]); ++i) {
        const size_t next = lengths[i];
        p = bo_realloc(p, next);
        assert(p && ((uintptr_t)p & 15) == 0);
        assert(bo_malloc_usable_size(p) >= next);
        for (size_t j = 0; j < old && j < next; ++j)
            assert(p[j] == (unsigned char)(i + j));
        for (size_t j = 0; j < next; ++j)
            p[j] = (unsigned char)(i + 1 + j);
        size_t cap = bo_malloc_usable_size(p);
        assert(!bo_realloc(p, SIZE_MAX));
        assert(bo_malloc_usable_size(p) == cap);
        old = next;
    }
    bo_free(p);
}

// Cover both cache hits and misses across class boundaries. Transfer all
// live blocks to a fresh thread after flushing the original cache.
static const size_t sizes[] = {
    0, 1, 16, 17, 64, 4096, 4592, 4593, 65520, 65521, 131056, 131057, 1048577
};
enum { COUNT = sizeof sizes / sizeof sizes[0] };

static void *verify_batch(void *opaque) {
    unsigned char **blocks = opaque;
    for (size_t i = 0; i < COUNT; ++i) {
        unsigned char *p = blocks[i];
        size_t n = sizes[i];
        assert(bo_malloc_usable_size(p) >= n);
        if (n) assert(p[n - 1] == i);
        bo_free(p);
    }
    bo_thread_flush();
    return NULL;
}

static void transfer_batch(void) {
    unsigned char *blocks[COUNT];
    for (size_t i = 0; i < COUNT; ++i) {
        size_t n = sizes[i];
        unsigned char *p = bo_calloc(1, n);
        assert(p && ((uintptr_t)p & 15) == 0 && bo_malloc_usable_size(p) >= n);
        if (n) {
            assert(!p[n - 1]);
        }
        bo_free(p);
        p = bo_malloc(n);
        assert(p && ((uintptr_t)p & 15) == 0 && bo_malloc_usable_size(p) >= n);
        if (n) p[n - 1] = (unsigned char)i;
        size_t cap = bo_malloc_usable_size(p);
        assert(!bo_realloc(p, SIZE_MAX));
        assert(bo_malloc_usable_size(p) == cap);
        blocks[i] = p;
    }
    bo_thread_flush();
    pthread_t worker;
    assert(!pthread_create(&worker, NULL, verify_batch, blocks));
    assert(!pthread_join(worker, NULL));
}

// Populate a page list beyond its base limit and exit without flushing.
// A slightly shorter request uses the complete 64 KiB run.
static void *warm_and_exit(void *unused) {
    (void)unused;
    void *blocks[16];
    for (int pass = 0; pass < 2; ++pass) {
        for (int i = 0; i < 16; ++i) {
            blocks[i] = bo_malloc(65536 - 16);
            assert(blocks[i]);
        }
        for (int i = 0; i < 16; ++i) bo_free(blocks[i]);
    }
    return NULL;
}

int main(void) {
    assert(bo_allocator_abi_version() == BO_ALLOCATOR_ABI_VERSION);
    assert(bo_allocator_initialize() == BO_OK);
    void *cached = bo_malloc(64);
    assert(cached);
    bo_free(cached);
    assert(bo_allocator_initialize() == BO_OK);
    assert(bo_allocator_initialize() == BO_OK);
    // Another thread cannot collect our cached block or lease.
    pthread_t warm;
    assert(!pthread_create(&warm, NULL, collect_elsewhere, NULL));
    assert(!pthread_join(warm, NULL));
    bo_collect();
    assert(!bo_reserved_bytes());
    assert(!pthread_create(&warm, NULL, warm_and_exit, NULL));
    assert(!pthread_join(warm, NULL));
    bo_collect();
    assert(!bo_reserved_bytes());
    bo_thread_set_locality(23);
    bo_free(NULL);
    assert(!bo_malloc_usable_size(NULL));
    unsigned char *small = bo_malloc(25);
    assert(small && bo_malloc_usable_size(small) == 32);
    memset(small, 0xe1, 32);
    small = bo_realloc(small, 33);
    assert(small && small[31] == 0xe1);
    bo_free(small);
    assert(!bo_malloc(SIZE_MAX));
    assert(!bo_calloc(SIZE_MAX, 2));
    assert(!bo_aligned_alloc(0, 0));
    assert(!bo_aligned_alloc(64, 33));
    void *p = (void *)(uintptr_t)1;
    assert(bo_posix_memalign(&p, 3, 7) == BO_EINVAL);
    assert(bo_posix_memalign(&p, 4096, SIZE_MAX) == BO_ENOMEM);
    assert(p == (void *)(uintptr_t)1);
    assert(bo_posix_memalign(&p, 4096, 127) == BO_OK);
    assert(((uintptr_t)p & 4095) == 0);
    memset(p, 0x5a, 127);
    assert(!bo_reallocarray(p, SIZE_MAX, 2));
    assert(!bo_realloc(p, SIZE_MAX));
    p = bo_realloc(p, 8193);
    assert(p && ((uintptr_t)p & 4095) == 0);
    for (int i = 0; i < 127; ++i) assert(((unsigned char *)p)[i] == 0x5a);
    pthread_t worker;
    assert(!pthread_create(&worker, NULL, consume, p));
    assert(!pthread_join(worker, NULL));
    bo_thread_set_locality(-1);
    resize_across_classes();
    transfer_batch();
    p = bo_calloc(4096, 2);
    assert(p);
    for (int i = 0; i < 8192; ++i) assert(!((unsigned char *)p)[i]);
    assert(!bo_realloc(p, 0));
    p = bo_aligned_alloc(1u << 21, 1u << 21);
    assert(p && ((uintptr_t)p % (1u << 21)) == 0);
    bo_free(p);
    p = bo_realloc(NULL, 0);
    assert(p);
    bo_free(p);
    bo_thread_set_automatic_collection(0);
    bo_thread_flush();
    bo_thread_set_automatic_collection(1);
    bo_collect();
    assert(!bo_reserved_bytes());
    return 0;
}
