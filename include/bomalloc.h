#ifndef BOMALLOC_H
#define BOMALLOC_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

#define BO_ALLOCATOR_ABI_VERSION 2u
#define BO_OK 0
#define BO_ENOMEM 12
#define BO_EINVAL 22

/* Pointers belong to the bo_* instance that issued them. Only that instance
 * may resize or free them, even when passed between threads or languages.
 * Errors return NULL or a status code. These APIs do not promise to set errno. */
uint32_t bo_allocator_abi_version(void);
/* Optional and idempotent. Preserves the calling thread's cache. */
int32_t bo_allocator_initialize(void);
void *bo_malloc(size_t size);
void *bo_calloc(size_t count, size_t size);
void *bo_aligned_alloc(size_t alignment, size_t size);
int32_t bo_posix_memalign(void **output, size_t alignment, size_t size);
/* With a non-null pointer, zero length frees and returns NULL. */
void *bo_realloc(void *pointer, size_t size);
void *bo_reallocarray(void *pointer, size_t count, size_t size);
void bo_free(void *pointer);
/* Writable capacity, possibly larger than the request. NULL returns zero.
 * A successful resize preserves min(old capacity, new size) payload bytes. */
size_t bo_malloc_usable_size(void *pointer);

/* These controls and statistics refer to this C heap only. */
/* The default is enabled. Zero suppresses sweeps during free bursts on this thread. */
void bo_thread_set_automatic_collection(int enabled);
/* Logical segment preference only. A negative value clears the preference. */
void bo_thread_set_locality(int32_t domain);
void bo_thread_flush(void);
size_t bo_collect(void);
size_t bo_reserved_bytes(void);
#ifdef __cplusplus
}
#endif
#endif
