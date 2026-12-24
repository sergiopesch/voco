/* Test only, preloaded into VOCO where the machine has no uinput: VOCO's virtual keyboard opens a
 * stand-in for /dev/uinput, and each key it writes goes to the private X server that VOCO_UINPUT_DISPLAY
 * names, as XTEST keys. A compositor nested there gets them beside the tester's keys on one keyboard, so
 * their modifiers add up, as KWin adds up all keyboards'. It shows nothing of the kernel's device, its
 * udev permission or the compositor finding it. Only a paste's keys and those of a fix by
 * keys (chord_keys.rs) pass.
 *
 *   cc -shared -fPIC -o uinput-shim.so uinput-shim.c -ldl -lX11 -lXtst
 */
#define _GNU_SOURCE
#include <X11/Xlib.h>
#include <X11/extensions/XTest.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <linux/uinput.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* VOCO also opens the device to see whether it may, with its keyboard already open. */
static char devices[4096];
static Display *display;

static int known(int code) {
    static const int keys[] = {KEY_LEFTSHIFT, KEY_LEFTCTRL, KEY_INSERT, KEY_PAGEUP, KEY_PAGEDOWN, KEY_HOME, KEY_LEFT, KEY_RIGHT};
    for (size_t at = 0; at < sizeof keys / sizeof *keys; at++)
        if (keys[at] == code)
            return 1;
    return 0;
}

static int ours(int fd) {
    return fd >= 0 && fd < (int)sizeof devices && devices[fd];
}

static int stand_in(const char *path) {
    if (!path || strcmp(path, "/dev/uinput"))
        return -1;
    const char *name = getenv("VOCO_UINPUT_DISPLAY");
    if (!name || (!display && !(display = XOpenDisplay(name))))
        return -1;
    int (*real)(const char *, int, ...) = dlsym(RTLD_NEXT, "open64");
    int fd = real("/dev/null", O_RDWR | O_CLOEXEC);
    if (fd >= 0 && fd < (int)sizeof devices)
        devices[fd] = 1;
    return fd;
}

#define OPEN(function)                                                      \
    int function(const char *path, int flags, ...) {                        \
        int fd = stand_in(path);                                            \
        if (fd >= 0)                                                        \
            return fd;                                                      \
        va_list arguments;                                                  \
        va_start(arguments, flags);                                         \
        mode_t mode = flags & (O_CREAT | O_TMPFILE) ? va_arg(arguments, mode_t) : 0; \
        va_end(arguments);                                                  \
        int (*real)(const char *, int, ...) = dlsym(RTLD_NEXT, #function);  \
        return real(path, flags, mode);                                     \
    }
OPEN(open)
OPEN(open64)

int ioctl(int fd, unsigned long request, ...) {
    va_list arguments;
    va_start(arguments, request);
    void *argument = va_arg(arguments, void *);
    va_end(arguments);
    if (ours(fd) && _IOC_TYPE(request) == UINPUT_IOCTL_BASE) {
        if (_IOC_NR(request) == 44) /* UI_GET_SYSNAME */
            strncpy(argument, "input99", _IOC_SIZE(request));
        if (request == UI_GET_VERSION)
            *(unsigned *)argument = UINPUT_VERSION;
        return 0;
    }
    int (*real)(int, unsigned long, ...) = dlsym(RTLD_NEXT, "ioctl");
    return real(fd, request, argument);
}

int close(int fd) {
    if (ours(fd))
        devices[fd] = 0;
    int (*real)(int) = dlsym(RTLD_NEXT, "close");
    return real(fd);
}

ssize_t write(int fd, const void *data, size_t size) {
    ssize_t (*real)(int, const void *, size_t) = dlsym(RTLD_NEXT, "write");
    if (!ours(fd))
        return real(fd, data, size);
    for (const struct input_event *event = data; (const char *)(event + 1) <= (const char *)data + size; event++) {
        if (event->type != EV_KEY)
            continue;
        if (!known(event->code)) {
            errno = EINVAL;
            return -1;
        }
        XTestFakeKeyEvent(display, event->code + 8, event->value, CurrentTime);
        XSync(display, False);
    }
    return size;
}
