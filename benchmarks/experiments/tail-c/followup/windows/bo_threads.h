#define WIN32_LEAN_AND_MEAN
#include <windows.h>
typedef struct { HANDLE handle; void *(*fn)(void*); void *arg; } pthread_t;

static DWORD WINAPI launch(void *thread) {
    pthread_t *t = thread;
    t->fn(t->arg);
    return 0;
}
static int pthread_create(pthread_t *t, void *opt, void *(*fn)(void*), void *arg) {
    t->fn = fn;
    t->arg = arg;
    t->handle = CreateThread(NULL, 0, launch, t, 0, NULL);
    return t->handle == NULL;
}
static int pthread_join(pthread_t t, void *result) {
    if (WaitForSingleObject(t.handle, 30000) != WAIT_OBJECT_0) return -1;
    return !CloseHandle(t.handle);
}
