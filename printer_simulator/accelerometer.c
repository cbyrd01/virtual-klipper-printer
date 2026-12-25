// An ADXL345 accelerometer on the toolhead of the CoreXY printer.
//
// It is calculated here and not in Python because Klipper reads 3200 values per second and needs
// the exact time of each step. The toolhead hangs on the belts like a weight on a spring: for each
// axis x'' + 2*damping*w*x' + w^2*x = w^2*u, where u is the position the motors have stepped to.
// Between two steps u is constant, so the movement can be calculated exactly.
#include <math.h>
#include <string.h>
#include "accelerometer.h"

// Made-up values, see "What the simulated hardware does" in README.md
static const double RESONANCE_HZ[2] = {58.0, 42.0};  // X and Y
#define DAMPING 0.08
#define NOISE 40.0            // mm/s^2, standard deviation

#define MM_PER_STEP 0.0125    // of a motor, as in corexy.py
#define GRAVITY 9806.65       // mm/s^2
#define SCALE (0.0039 * GRAVITY)  // mm/s^2 per count of the chip
#define FIFO_SIZE 32

enum { DEVID = 0x00, BW_RATE = 0x2c, POWER_CTL = 0x2d, DATAX0 = 0x32, FIFO_CTL = 0x38 };

static struct { double y, v; } axes[2];  // distance to u and speed of the toolhead
static int64_t axes_time;
static uint8_t regs[0x40] = {[DEVID] = 0xe5};
static int16_t fifo[FIFO_SIZE][3];
static unsigned fifo_first, fifo_count;
static int64_t sample_time, sample_interval;
static uint32_t random_state = 1;

int accel_measuring = 0;

static void move_to(int64_t now) {
    double dt = (now - axes_time) / 1e9;
    if (dt <= 0) return;
    axes_time = now;
    for (int i = 0; i < 2; i++) {
        double w = 2 * M_PI * RESONANCE_HZ[i], a = DAMPING * w, wd = w * sqrt(1 - DAMPING * DAMPING);
        double e = exp(-a * dt), c = cos(wd * dt), s = sin(wd * dt) / wd;
        double y = axes[i].y, v = axes[i].v;
        axes[i].y = e * (y * (c + a * s) + v * s);
        axes[i].v = e * (v * (c - a * s) - y * w * w * s);
    }
}

static double noise(void) {  // the sum of 12 random numbers is close to a normal distribution
    double sum = -6;
    for (int i = 0; i < 12; i++) {
        random_state = random_state * 1664525 + 1013904223;
        sum += random_state / 4294967296.0;
    }
    return sum * NOISE;
}

static void take_samples(int64_t now) {
    for (; sample_time <= now; sample_time += sample_interval) {
        move_to(sample_time);
        // A full FIFO loses its oldest sample
        if (fifo_count == FIFO_SIZE) fifo_first++, fifo_count--;
        int16_t *sample = fifo[(fifo_first + fifo_count++) % FIFO_SIZE];
        for (int i = 0; i < 3; i++) {
            double value = GRAVITY;
            if (i < 2) {
                double w = 2 * M_PI * RESONANCE_HZ[i];
                value = -2 * DAMPING * w * axes[i].v - w * w * axes[i].y;
            }
            sample[i] = lrint(fmax(-4096, fmin(4095, (value + noise()) / SCALE)));
        }
    }
}

void accel_step(int motor, int forward, int64_t now) {
    take_samples(now);
    move_to(now);
    // Motor 0 moves X and Y the same way, motor 1 moves them opposite ways
    double half = (forward ? MM_PER_STEP : -MM_PER_STEP) / 2;
    axes[0].y -= half;
    axes[1].y -= motor ? -half : half;
}

static void write_register(int reg, uint8_t value, int64_t now) {
    regs[reg] = value;
    if (reg != POWER_CTL) return;
    accel_measuring = (value & 0x08) != 0;
    memset(axes, 0, sizeof(axes));
    fifo_first = fifo_count = 0;
    sample_interval = llrint(1e9 / (3200 >> (0x0f - (regs[BW_RATE] & 0x0f))));
    axes_time = now;
    sample_time = now + sample_interval;
}

void accel_transfer(uint8_t *data, int len, int64_t now) {
    int reg = data[0] & 0x3f;
    if (!(data[0] & 0x80)) {
        if (len > 1) write_register(reg, data[1], now);
        return;
    }
    if (reg == DATAX0 && accel_measuring) {
        take_samples(now);
        if (fifo_count) {
            memcpy(&regs[DATAX0], fifo[fifo_first++ % FIFO_SIZE], 6);
            fifo_count--;
        }
    } else if (accel_measuring) {
        take_samples(now);
    }
    regs[FIFO_CTL + 1] = fifo_count;
    for (int i = 1; i < len; i++) data[i] = regs[(reg + i - 1) & 0x3f];
}
