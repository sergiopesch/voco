/* Valgrind doesn't know seccomp(2), which VOCO's speech worker needs to start. Lab only. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdarg.h>
long syscall(long n, ...) {
    static long (*real)(long, ...);
    if (!real) real = dlsym(RTLD_NEXT, "syscall");
    va_list a; va_start(a, n); long v[6]; for (int i = 0; i < 6; i++) v[i] = va_arg(a, long); va_end(a);
    return n == 317 ? 0 : real(n, v[0], v[1], v[2], v[3], v[4], v[5]);
}
