// fake_hardware_bridge.c
//
// Compile: gcc -shared -fPIC -o fake_hardware_bridge.so fake_hardware_bridge.c -ldl
// Usage:   LD_PRELOAD=./fake_hardware_bridge.so ./klipper.elf
//
// Opens a Socket in FAKE_HARDWARE_SOCKET and listens for requests to simulate ADC and GPIO.
// default GPIO Value is 0, default ADC value is 0 (12-bit: 0-4095). Requests are simple text commands:
//   GET analogN          → N=0..7 for ADC, Response is ADC value (0-4095)
//   GET chipN_gpioM     → N=Chip-Number, M=Pin-Number, Response is 0 or 1
//   SET chipN_gpioM V   → N=Chip-Number, M=Pin-Number, V=0 or 1, sets the GPIO value
#define _GNU_SOURCE
#include <dlfcn.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
#include <sys/ioctl.h>
#include <linux/gpio.h>
#include <linux/spi/spidev.h>

#include <sys/mman.h>
#include <stdint.h>
#include <time.h>
#include <sys/socket.h>
#include <sys/un.h>
#include "accelerometer.h"
#include "tmc2240.h"
#define MAX_FAKE_FDS 128
#define SOCKET_PATH_ENV "FAKE_HARDWARE_SOCKET"
#define SOCKET_TIMEOUT_MS 100

/*
Bridge overrides syscalls like open, ioctl, pread, access and close to intercept calls to ADC and GPIO devices.
For ADC: when Klipper tries to open /sys/bus/iio/devices/iio:device0/in_voltageN_raw, we return a dummy fd and track it as an ADC channel
For GPIO: when Klipper tries to open /dev/gpiochipN, we return a dummy fd and track it as a GPIO chip. 
Then we handle ioctls to provide chip info, line info, and line handle requests, and we track line handles to simulate GPIO reads/writes.
*/
static int   (*real_open)(const char*, int, ...)   = NULL;
static int   (*real_close)(int)                    = NULL;
static int   (*real_ioctl)(int, unsigned long, ...) = NULL;
static int   (*real_access)(const char*, int)      = NULL;
static ssize_t (*real_pread)(int, void*, size_t, off_t) = NULL;
static ssize_t (*real_write)(int, const void*, size_t) = NULL;
static int   (*real_clock_gettime)(clockid_t, struct timespec*) = NULL;
static int   (*real_timer_settime)(timer_t, int, const struct itimerspec*, struct itimerspec*) = NULL;

static void init_real_funcs(void) {
    if (!real_open)   real_open   = dlsym(RTLD_NEXT, "open");
    if (!real_close)  real_close  = dlsym(RTLD_NEXT, "close");
    if (!real_ioctl)  real_ioctl  = dlsym(RTLD_NEXT, "ioctl");
    if (!real_access) real_access = dlsym(RTLD_NEXT, "access");
    if (!real_pread)  real_pread  = dlsym(RTLD_NEXT, "pread");
    if (!real_write)  real_write  = dlsym(RTLD_NEXT, "write");
    if (!real_clock_gettime) real_clock_gettime = dlsym(RTLD_NEXT, "clock_gettime");
    if (!real_timer_settime) real_timer_settime = dlsym(RTLD_NEXT, "timer_settime");
}


// ─────────────────────────────────────────────────────────
// FD Tracking
// ─────────────────────────────────────────────────────────

typedef enum { FD_NONE, FD_ADC, FD_GPIO_CHIP, FD_GPIO_LINE, FD_SPI } FdType;

typedef struct {
    int    fd;
    FdType type;
    int    channel;                      // ADC: Channel Number, SPI: motor driver or ACCELEROMETER
    int    chip;                         // GPIO: Chip Number
    int    line_offsets[GPIOHANDLES_MAX]; // GPIO Line: which Pins
    int    num_lines;
    double edges, edges_ms;               // GPIO Line: position in a square wave and its time
} FakeFd;

static FakeFd fake_fds[MAX_FAKE_FDS];

static FakeFd *find_fake_fd(int fd) {
    for (int i = 0; i < MAX_FAKE_FDS; i++)
        if (fake_fds[i].type != FD_NONE && fake_fds[i].fd == fd)
            return &fake_fds[i];
    return NULL;
}

static FakeFd *alloc_fake_fd(int fd, FdType type) {
    for (int i = 0; i < MAX_FAKE_FDS; i++) {
        if (fake_fds[i].type == FD_NONE) {
            memset(&fake_fds[i], 0, sizeof(FakeFd));
            fake_fds[i].fd   = fd;
            fake_fds[i].type = type;
            return &fake_fds[i];
        }
    }
    return NULL;
}

static void free_fake_fd(int fd) {
    FakeFd *f = find_fake_fd(fd);
    if (f) f->type = FD_NONE;
}

static int make_dummy_fd(void) {
    return real_open("/dev/null", O_RDONLY);
}



// ─────────────────────────────────────────────────────────
// Socket Communication
// ─────────────────────────────────────────────────────────

static int hw_debug(void) {
    static int dbg = -1;
    if (dbg < 0) dbg = getenv("FAKE_HW_DEBUG") != NULL;
    return dbg;
}

// Pin the MCU process in memory. "klipper.elf -r" would do this itself (mlockall together with
// SCHED_FIFO), but it exits on EPERM as user "printer", so scripts/start_mcu.sh only sets the
// priority with chrt. Without mlockall, pages of the idle MCU can be swapped out or reclaimed;
// the page fault on the next step then stalls the MCU for milliseconds and it shuts down with
// "Stepper too far in past". Needs a large enough memlock limit (docker-compose.yml: ulimits).
// Every hook call runs inside the MCU's timer loop. A call that takes a millisecond delays the
// next step; report such outliers so a stall can be told apart from one outside the hook.
#define SLOW_CALL_MS 1.0
static double hw_now_ms(void) {
    struct timespec t;
    init_real_funcs();
    real_clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec * 1e3 + (double)t.tv_nsec / 1e6;
}

static void hw_report_slow(const char *what, const char *key, double start_ms) {
    double ms = hw_now_ms() - start_ms;
    if (ms >= SLOW_CALL_MS)
        fprintf(stderr, "[fake_hw] slow %s %s: %.2f ms\n", what, key, ms);
}

__attribute__((constructor))
static void hw_lock_memory(void) {
    if (mlockall(MCL_CURRENT | MCL_FUTURE) == 0) {
        fprintf(stderr, "[fake_hw] MCU memory locked (mlockall)\n");
        return;
    }
    fprintf(stderr, "[fake_hw] mlockall failed: %s (raise the memlock ulimit, see docker-compose.yml)\n",
            strerror(errno));
}

// Persistent connection to the Python server: one socket for all requests instead of one
// connection (and one Python thread) per GPIO toggle, which was too slow for step pulses.
static int hw_sock = -1;
static void hw_reset_connection(void);

static int hw_connect(void) {
    if (hw_sock >= 0) return hw_sock;
    const char *socket_path = getenv(SOCKET_PATH_ENV);
    if (!socket_path) return -1;
    int sock = socket(AF_UNIX, SOCK_STREAM, 0);
    if (sock < 0) return -1;
    struct sockaddr_un addr = {0};
    addr.sun_family = AF_UNIX;
    strncpy(addr.sun_path, socket_path, sizeof(addr.sun_path) - 1);
    if (connect(sock, (struct sockaddr*)&addr, sizeof(addr)) < 0) {
        close(sock);
        return -1;
    }
    struct timeval tv = { .tv_sec = 0, .tv_usec = SOCKET_TIMEOUT_MS * 1000 };
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    hw_sock = sock;
    return hw_sock;
}

// Outgoing messages are queued here and sent without ever blocking the MCU. A unix socket
// accounts ~1 KB of kernel memory per small send, so its buffer holds only a few hundred
// step messages; a short stall of the Python server then blocked send() and the MCU
// missed its step times. The queue absorbs such stalls (1 MB = tens of thousands of steps).
static char hw_wbuf[1 << 20];
static size_t hw_wlen = 0;

static void hw_flush(void) {
    int sock = hw_connect();
    if (sock < 0) return;
    size_t off = 0;
    while (off < hw_wlen) {
        ssize_t n = send(sock, hw_wbuf + off, hw_wlen - off, MSG_NOSIGNAL | MSG_DONTWAIT);
        if (n > 0) { off += (size_t)n; continue; }
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) break;
        hw_reset_connection();
        return;
    }
    memmove(hw_wbuf, hw_wbuf + off, hw_wlen - off);
    hw_wlen -= off;
}

static int hw_send(const char *msg) {
    size_t len = strlen(msg);
    if (hw_wlen + len > sizeof(hw_wbuf)) hw_flush();
    if (hw_wlen + len > sizeof(hw_wbuf)) return -1;  // simulator far behind: drop the message
    memcpy(hw_wbuf + hw_wlen, msg, len);
    hw_wlen += len;
    hw_flush();
    return hw_sock;
}

// Input values (endstops, ADC, sensors) are cached in the hook. The first read of a key
// subscribes to it ("SUB key"); from then on the server pushes "VAL key value" whenever the
// value changes. Reads never wait for Python, so the MCU's step timers are never delayed.
#define MAX_CACHED 64
static struct { char key[32]; int value; } hw_cache[MAX_CACHED];
static int hw_cache_len = 0;
static char hw_rbuf[8192];
static size_t hw_rlen = 0;

static int cache_find(const char *key) {
    for (int i = 0; i < hw_cache_len; i++)
        if (strcmp(hw_cache[i].key, key) == 0) return i;
    return -1;
}

static void cache_store(const char *key, int value) {
    int i = cache_find(key);
    if (i < 0) {
        if (hw_cache_len >= MAX_CACHED) return;
        i = hw_cache_len++;
        snprintf(hw_cache[i].key, sizeof(hw_cache[i].key), "%s", key);
    }
    hw_cache[i].value = value;
}

static void hw_reset_connection(void) {
    if (hw_sock >= 0) close(hw_sock);
    hw_sock = -1;
    hw_rlen = 0;
    hw_wlen = 0;
    hw_cache_len = 0;  // resubscribe after a reconnect
}

// Read whatever the server has pushed and update the cache. With wait_ms > 0 block up to that
// long for the first data (only used for the initial subscription of a key).
static void hw_poll(int wait_ms) {
    if (hw_wlen) hw_flush();  // also drain queued messages when nothing new is written
    int sock = hw_connect();
    if (sock < 0) return;
    for (;;) {
        int flags = MSG_DONTWAIT;
        if (wait_ms > 0) {
            struct timeval tv = { .tv_sec = wait_ms / 1000, .tv_usec = (wait_ms % 1000) * 1000 };
            setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
            flags = 0;
        }
        if (hw_rlen >= sizeof(hw_rbuf) - 1) hw_rlen = 0;  // overlong garbage, drop it
        ssize_t r = recv(sock, hw_rbuf + hw_rlen, sizeof(hw_rbuf) - 1 - hw_rlen, flags);
        if (r == 0) { hw_reset_connection(); return; }
        if (r < 0) return;  // nothing (more) to read right now
        hw_rlen += (size_t)r;
        size_t start = 0;
        for (size_t i = 0; i < hw_rlen; i++) {
            if (hw_rbuf[i] != '\n') continue;
            hw_rbuf[i] = '\0';
            char key[32];
            int value;
            if (sscanf(hw_rbuf + start, "VAL %31s %d", key, &value) == 2) cache_store(key, value);
            start = i + 1;
        }
        memmove(hw_rbuf, hw_rbuf + start, hw_rlen - start);
        hw_rlen -= start;
        if (wait_ms > 0) return;
    }
}

static int read_value(const char *key, int fallback) {
    hw_poll(0);
    int i = cache_find(key);
    if (i >= 0) return hw_cache[i].value;
    // first read of this key: subscribe and wait for the initial value (only at startup)
    char request[64];
    snprintf(request, sizeof(request), "SUB %s\n", key);
    if (hw_send(request) < 0) return fallback;
    for (int attempt = 0; attempt < 20 && (i = cache_find(key)) < 0; attempt++) {
        hw_flush();
        hw_poll(SOCKET_TIMEOUT_MS);
    }
    return i >= 0 ? hw_cache[i].value : fallback;
}

// 0 and 1 are the level of a pin. A higher value is a square wave with that many edges per second,
// for a tachometer: the server can't push single edges that fast.
static int gpio_level(FakeFd *line, int value) {
    double now = hw_now_ms(), elapsed = now - line->edges_ms;
    line->edges_ms = now;
    if (value < 2) return value;
    line->edges += value * elapsed / 1e3;
    return (int64_t)line->edges & 1;
}

static void write_value(const char *key, int value) {
    // fire-and-forget: the server does not answer SETQ, the MCU does not wait
    char request[64];
    snprintf(request, sizeof(request), "SETQ %s %d\n", key, value);
    hw_send(request);
    hw_poll(0);  // keep pushed values flowing so the server never blocks on a full socket
}



// ─────────────────────────────────────────────────────────
// clock_gettime(), timer_settime() — the clock of the simulated MCU
// ─────────────────────────────────────────────────────────

// On a real MCU the clock and the CPU can't get out of step. Here the host can wake or run the
// process milliseconds late while CLOCK_MONOTONIC runs on. In a VM that is normal after a sleep
// of 10 ms, even with SCHED_FIFO and locked memory. Klipper then finds its steps too late and
// shuts down with "Stepper too far in past". So the MCU gets a clock that stands still while the
// process does: if the process is later than MAX_LATE_NS, the clock falls behind by the excess.
// It then runs 1/CATCH_UP faster until it is level with CLOCK_MONOTONIC again.
//
// The clock never falls more than MAX_BEHIND_NS behind. Longer delays, such as a paused container
// or a sleeping computer, are logged and reach Klipper, and its own checks shut the printer down.
// A Mac with Docker Desktop stands still for more than 100 ms now and then. With this limit Klippy
// still follows the clock after 300 ms, but no longer reliably after 600 ms.
// Every minute the log says how often and how long the clock was held.
#define NS 1000000000LL
#define MAX_LATE_NS 400000LL       // must stay well below the 1 ms that Klipper tolerates
#define CATCH_UP 8
#define MAX_BEHIND_NS 300000000LL
#define REPORT_NS (60 * NS)
static int64_t clk_real = 0;       // CLOCK_MONOTONIC at the last reading, 0 until the MCU starts
static int64_t clk_mcu = 0;        // the MCU time given for it
static int64_t clk_deadline = 0;   // MCU time at which the armed timer fires, 0 if it has fired
static int64_t held_since = 0, held_sum = 0, held_longest = 0, held_behind = 0;
static int held_count = 0;

static void count_hold(int64_t held, int64_t behind) {
    held_count++;
    held_sum += held;
    if (held > held_longest) held_longest = held;
    if (behind > held_behind) held_behind = behind;
}

static void report_holds(int64_t real) {
    if (real - held_since < REPORT_NS) return;
    if (held_count)
        fprintf(stderr, "[fake_hw] MCU clock held %d times in %.0f s: %.1f ms in total, "
                "longest %.1f ms, at most %.1f ms behind real time\n", held_count,
                (real - held_since) / 1e9, held_sum / 1e6, held_longest / 1e6, held_behind / 1e6);
    held_since = real;
    held_sum = held_longest = held_behind = 0;
    held_count = 0;
}

int clock_gettime(clockid_t id, struct timespec *ts) {
    init_real_funcs();
    int ret = real_clock_gettime(id, ts);
    if (ret || id != CLOCK_MONOTONIC || !clk_real) return ret;
    int64_t real = ts->tv_sec * NS + ts->tv_nsec;
    int64_t elapsed = real - clk_real, behind = clk_real - clk_mcu;
    int64_t now = clk_mcu + elapsed + (elapsed / CATCH_UP < behind ? elapsed / CATCH_UP : behind);
    // The MCU sleeps until the deadline. Without one it is busy and reads the clock all the time.
    int64_t latest = (clk_deadline > clk_mcu ? clk_deadline : clk_mcu) + MAX_LATE_NS;
    if (latest < real - MAX_BEHIND_NS) {
        fprintf(stderr, "[fake_hw] host held up the MCU for %.1f ms, too long to hide\n",
                (real - latest) / 1e6);
        latest = real - MAX_BEHIND_NS;
    }
    if (now > latest) {
        count_hold(now - latest, real - latest);
        now = latest;
    }
    report_holds(real);
    if (now >= clk_deadline) clk_deadline = 0;
    clk_real = real;
    clk_mcu = now;
    ts->tv_sec = now / NS;
    ts->tv_nsec = now % NS;
    return 0;
}

int timer_settime(timer_t id, int flags, const struct itimerspec *new, struct itimerspec *old) {
    init_real_funcs();
    if (!clk_real) {
        struct timespec now;
        real_clock_gettime(CLOCK_MONOTONIC, &now);
        clk_real = clk_mcu = held_since = now.tv_sec * NS + now.tv_nsec;
    }
    // Klipper only uses absolute times. A time in the past means "fire now".
    struct itimerspec it = *new;
    clk_deadline = it.it_value.tv_sec * NS + it.it_value.tv_nsec;
    int64_t wait = clk_deadline - clk_mcu, behind = clk_real - clk_mcu;
    if (wait > 0) {
        // The same catching up as in clock_gettime(), solved for the time that has to elapse
        int64_t gain = wait / (CATCH_UP + 1);
        int64_t fires = clk_real + wait - (gain < behind ? gain : behind);
        it.it_value.tv_sec = fires / NS;
        it.it_value.tv_nsec = fires % NS;
    }
    return real_timer_settime(id, flags, &it, old);
}

// ─────────────────────────────────────────────────────────
// SPI: motor drivers at /dev/spidev0.0 to 0.6, the accelerometer at /dev/spidev1.0
// ─────────────────────────────────────────────────────────

#define ACCELEROMETER TMC_COUNT
static int spi_used = 0;

// What Python says about a driver: errors to report, and whether its motor is stuck
static int tmc_state(int driver) {
    char key[8];
    snprintf(key, sizeof(key), "tmc%d", driver);
    return read_value(key, 0);
}

static void spi_transfer(int device, uint8_t *data, int len) {
    if (device == ACCELEROMETER) accel_transfer(data, len, clk_mcu);
    else tmc_transfer(device, data, len, tmc_state(device), clk_mcu);
}

// Klipper sends with write() when it doesn't need the answer
ssize_t write(int fd, const void *buf, size_t count) {
    init_real_funcs();
    if (spi_used) {
        FakeFd *f = find_fake_fd(fd);
        uint8_t data[16];
        if (f && f->type == FD_SPI && count && count <= sizeof(data)) {
            memcpy(data, buf, count);
            spi_transfer(f->channel, data, count);
            return count;
        }
    }
    return real_write(fd, buf, count);
}

// The motor drivers by gpiochip: X, Y, Z, extruder, Z1, Z2, Z3. Line 0 is the step pin, line 1 the
// direction. Returns the value for Python, which counts a step whenever it gets a 1.
static int motor_pin(int chip, int line, int value) {
    static const int driver_of_chip[] = {-1, 0, 1, 2, 6, -1, -1, 3, 4, 5};
    static int forward[TMC_COUNT];
    int driver = chip < 10 && line < 2 ? driver_of_chip[chip] : -1;
    if (driver < 0) return value;
    if (line == 1) return forward[driver] = value;
    int step = tmc_step(driver, forward[driver], value, clk_mcu);
    if (step && accel_measuring && driver < 2) accel_step(driver, forward[driver], clk_mcu);
    return step;
}

// ─────────────────────────────────────────────────────────
// open()
// ─────────────────────────────────────────────────────────

int open(const char *path, int flags, ...) {
    init_real_funcs();
    mode_t mode = 0;
    if (flags & (O_CREAT | O_TMPFILE)) {
        va_list args;
        va_start(args, flags);
        mode = va_arg(args, mode_t);
        va_end(args);
    }

    // ADC: /sys/bus/iio/devices/iio:device0/in_voltageN_raw
    if (strstr(path, "in_voltage") && strstr(path, "_raw")) {
        int channel = 0;
        const char *p = strstr(path, "in_voltage");
        if (p) channel = atoi(p + strlen("in_voltage"));

        int fd = make_dummy_fd();
        if (fd < 0) return -1;
        FakeFd *f = alloc_fake_fd(fd, FD_ADC);
        if (!f) { real_close(fd); errno = ENOMEM; return -1; }
        f->channel = channel;
        if (hw_debug()) fprintf(stderr, "[fake_hw] open ADC channel %d -> fd %d\n", channel, fd);
        return fd;
    }

    // GPIO: /dev/gpiochipN
    if (strstr(path, "/dev/gpiochip")) {
        int chip = 0;
        sscanf(path, "/dev/gpiochip%d", &chip);
        int fd = make_dummy_fd();
        if (fd < 0) return -1;
        FakeFd *f = alloc_fake_fd(fd, FD_GPIO_CHIP);
        if (!f) { real_close(fd); errno = ENOMEM; return -1; }
        f->chip = chip;
        if (hw_debug()) fprintf(stderr, "[fake_hw] open gpiochip%d -> fd %d\n", chip, fd);
        return fd;
    }

    // SPI: /dev/spidevB.D
    int bus, device;
    if (sscanf(path, "/dev/spidev%d.%d", &bus, &device) == 2) {
        if (bus == 1 && device == 0) device = ACCELEROMETER;
        else if (bus != 0 || device >= TMC_COUNT) { errno = ENOENT; return -1; }
        int fd = make_dummy_fd();
        if (fd < 0) return -1;
        FakeFd *f = alloc_fake_fd(fd, FD_SPI);
        if (!f) { real_close(fd); errno = ENOMEM; return -1; }
        f->channel = device;
        spi_used = 1;
        return fd;
    }

    return real_open(path, flags, mode);
}

int open64(const char *path, int flags, ...) {
    mode_t mode = 0;
    if (flags & (O_CREAT | O_TMPFILE)) {
        va_list args;
        va_start(args, flags);
        mode = va_arg(args, mode_t);
        va_end(args);
    }
    return open(path, flags, mode);
}

// ─────────────────────────────────────────────────────────
// access() — Klipper checks if /dev/gpiochipN exists
// ─────────────────────────────────────────────────────────

int access(const char *path, int mode) {
    init_real_funcs();
    if (strstr(path, "/dev/gpiochip")) {
        if (hw_debug()) fprintf(stderr, "[fake_hw] access(%s) -> OK\n", path);
        return 0;
    }
    return real_access(path, mode);
}

// ─────────────────────────────────────────────────────────
// pread() — Read ADC values when Klipper tries to read from the in_voltageN_raw files
// ─────────────────────────────────────────────────────────

ssize_t pread(int fd, void *buf, size_t count, off_t offset) {
    init_real_funcs();
    FakeFd *f = find_fake_fd(fd);
    if (f && f->type == FD_ADC) {
        char key[32];
        snprintf(key, sizeof(key), "analog%d", f->channel);
        double t0 = hw_now_ms();
        int value = read_value(key, 0); // Default 0 für 12-bit ADC
        hw_report_slow("pread", key, t0);

        char tmp[32];
        int len = snprintf(tmp, sizeof(tmp), "%d\n", value);
        if (offset >= len) return 0;
        size_t n = (size_t)(len - offset) < count ? (size_t)(len - offset) : count;
        memcpy(buf, tmp + offset, n);
        if (hw_debug()) fprintf(stderr, "[fake_hw] pread ADC channel %d = %d\n", f->channel, value);
        return (ssize_t)n;
    }
    return real_pread(fd, buf, count, offset);
}

// ─────────────────────────────────────────────────────────
// ioctl() — GPIO v1 ABI (used by Klipper)
// ─────────────────────────────────────────────────────────

int ioctl(int fd, unsigned long request, ...) {
    init_real_funcs();
    va_list args;
    va_start(args, request);
    void *arg = va_arg(args, void*);
    va_end(args);

    FakeFd *f = find_fake_fd(fd);
    if (!f) return real_ioctl(fd, request, arg);

    if (f->type == FD_SPI) {
        if (request == SPI_IOC_MESSAGE(1)) {  // Klipper sends and receives in the same buffer
            struct spi_ioc_transfer *transfer = arg;
            spi_transfer(f->channel, (uint8_t *)(uintptr_t)transfer->rx_buf, transfer->len);
        }
        return 0;
    }

    // ── Chip-Info ────────────────────────────────────────
    if (request == GPIO_GET_CHIPINFO_IOCTL) {
        struct gpiochip_info *info = (struct gpiochip_info *)arg;
        memset(info, 0, sizeof(*info));
        snprintf(info->name,  sizeof(info->name),  "gpiochip%d", f->chip);
        snprintf(info->label, sizeof(info->label), "fake-gpio%d", f->chip);
        info->lines = 64;
        if (hw_debug()) fprintf(stderr, "[fake_hw] ioctl CHIPINFO chip%d\n", f->chip);
        return 0;
    }

    // ── Line-Info ────────────────────────────────────────
    if (request == GPIO_GET_LINEINFO_IOCTL) {
        struct gpioline_info *info = (struct gpioline_info *)arg;
        snprintf(info->name, sizeof(info->name), "gpio%u", info->line_offset);
        info->flags = 0;
        info->consumer[0] = '\0';
        return 0;
    }

    // ── Line handle request → return a new fd for the line ──
    if (request == GPIO_GET_LINEHANDLE_IOCTL) {
        struct gpiohandle_request *req = (struct gpiohandle_request *)arg;
        int line_fd = make_dummy_fd();
        if (line_fd < 0) { errno = ENOMEM; return -1; }
        FakeFd *lf = alloc_fake_fd(line_fd, FD_GPIO_LINE);
        if (!lf) { real_close(line_fd); errno = ENOMEM; return -1; }
        lf->chip      = f->chip;
        lf->num_lines = req->lines;
        for (int i = 0; i < (int)req->lines && i < GPIOHANDLES_MAX; i++)
            lf->line_offsets[i] = req->lineoffsets[i];
        req->fd = line_fd;
        if (hw_debug()) fprintf(stderr, "[fake_hw] ioctl GET_LINEHANDLE lines=%d -> fd %d\n",
                req->lines, line_fd);
        return 0;
    }

    // ── read GPIO ─────────────────────────────────────────
    if (request == GPIOHANDLE_GET_LINE_VALUES_IOCTL) {
        struct gpiohandle_data *data = (struct gpiohandle_data *)arg;
        memset(data, 0, sizeof(*data));
        for (int i = 0; i < f->num_lines && i < GPIOHANDLES_MAX; i++) {
            char key[32];
            snprintf(key, sizeof(key), "chip%d_gpio%d", f->chip, f->line_offsets[i]);
            double t0 = hw_now_ms();
            // Line 4 of the chips of X and Y is the DIAG1 pin of their drivers
            if ((f->chip == 1 || f->chip == 2) && f->line_offsets[i] == 4)
                data->values[i] = tmc_diag(f->chip - 1, tmc_state(f->chip - 1), clk_mcu);
            else data->values[i] = gpio_level(f, read_value(key, 0));
            hw_report_slow("GET", key, t0);
            if (hw_debug()) fprintf(stderr, "[fake_hw] ioctl GET %s = %d\n", key, data->values[i]);
        }
        return 0;
    }

    // ── write GPIO ───────────────────────────────────────
    if (request == GPIOHANDLE_SET_LINE_VALUES_IOCTL) {
        struct gpiohandle_data *data = (struct gpiohandle_data *)arg;
        for (int i = 0; i < f->num_lines && i < GPIOHANDLES_MAX; i++) {
            char key[32];
            snprintf(key, sizeof(key), "chip%d_gpio%d", f->chip, f->line_offsets[i]);
            if (hw_debug()) fprintf(stderr, "[fake_hw] ioctl SET %s = %d\n", key, data->values[i]);
            double t0 = hw_now_ms();
            write_value(key, motor_pin(f->chip, f->line_offsets[i], data->values[i]));
            hw_report_slow("SET", key, t0);
        }
        return 0;
    }

    // Unsupported ioctls on fake fds
    errno = ENOTTY;
    return -1;
}

// ─────────────────────────────────────────────────────────
// close()
// ─────────────────────────────────────────────────────────

int close(int fd) {
    init_real_funcs();
    free_fake_fd(fd);
    return real_close(fd);
}