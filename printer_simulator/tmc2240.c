// TMC2240 stepper drivers of the CoreXY printer, as far as Klipper uses them.
//
// Each driver is a table of registers. Klipper writes its settings into it and reads them back. The
// drivers count the motor steps, and Python tells them which errors to report and whether the
// motor is stuck at the end of its axis.
#include <math.h>
#include <string.h>
#include "tmc2240.h"

// Made-up values, see "What the simulated hardware does" in README.md
#define TEMPERATURE 45
#define TEMPERATURE_WARNING 130
#define TEMPERATURE_ERROR 165
#define SUPPLY_VOLTAGE 24.0
// StallGuard2 reports a stall at 0. A higher sgt adds to the value, so it makes it less sensitive.
#define SG2_MOVING 60
#define SG2_STALLED (-20)
#define SG2_PER_SGT 8
// StallGuard4 reports a stall below 2 * sg4_thrs
#define SG4_MOVING 200
#define SG4_STALLED 40

enum {
    GCONF = 0x00, GSTAT = 0x01, IOIN = 0x04, IHOLD_IRUN = 0x10, TSTEP = 0x12, TPWMTHRS = 0x13,
    TCOOLTHRS = 0x14, THIGH = 0x15, ADC_VSUPPLY_AIN = 0x50, ADC_TEMP = 0x51, OTW_OV_VTH = 0x52,
    MSCNT = 0x6a, MSCURACT = 0x6b, CHOPCONF = 0x6c, COOLCONF = 0x6d, DRV_STATUS = 0x6f,
    SG4_THRS = 0x74, SG4_RESULT = 0x75,
};

#define GCONF_EN_PWM_MODE (1 << 2)
#define GCONF_DIAG1_STALL (1 << 8)
#define GSTAT_RESET (1 << 0)
#define GSTAT_DRV_ERR (1 << 1)
#define CHOPCONF_DEDGE (1 << 29)   // step on both edges
#define STATUS_SHORT (3 << 12 | 3 << 27)
#define STATUS_STEALTH (1 << 14)
#define STATUS_STALLGUARD (1 << 24)
#define STATUS_OT (1 << 25)
#define STATUS_OTPW (1 << 26)
#define STATUS_OPEN_LOAD (3 << 29)
#define STATUS_STANDSTILL (1u << 31)

#define NS_PER_CLOCK 80            // 12.5 MHz
#define TSTEP_MAX 0xfffff          // the motor stands still
#define SG_DISTANCE (4 * 256)      // StallGuard needs four full steps for a value

typedef struct {
    uint32_t regs[0x80];
    uint32_t reply;                // the answer to a request comes with the next one
    int used, state, forward;
    int distance;                  // in 1/256 steps since the motor stood still or turned round
    int64_t last_step, step_time;
} Driver;

static Driver drivers[TMC_COUNT];

static void reset(Driver *d) {
    // The other registers are 0 here. Klipper writes all settings before it uses the motor.
    memset(d->regs, 0, sizeof(d->regs));
    d->regs[GSTAT] = GSTAT_RESET;
    d->regs[IOIN] = 0x40000000;    // version
    d->regs[OTW_OV_VTH] = 0x0b920f25;
    d->regs[ADC_VSUPPLY_AIN] = lrint(SUPPLY_VOLTAGE / 0.009732);
    d->step_time = 0;
}

static void set_state(Driver *d, int state) {
    if (!d->used || (state & TMC_RESET && !(d->state & TMC_RESET))) reset(d);
    d->used = 1;
    d->state = state;
}

// The time of a 1/256 step in clocks
static uint32_t tstep(const Driver *d, int64_t now) {
    if (!d->step_time || now - d->last_step > (int64_t)TSTEP_MAX * NS_PER_CLOCK) return TSTEP_MAX;
    int mres = d->regs[CHOPCONF] >> 24 & 0x0f;
    int64_t clocks = (d->step_time << mres) / 256 / NS_PER_CLOCK;
    return clocks < TSTEP_MAX ? clocks : TSTEP_MAX;
}

static int stealthchop(const Driver *d, uint32_t step) {
    return d->regs[GCONF] & GCONF_EN_PWM_MODE && step >= d->regs[TPWMTHRS];
}

static int sg2_result(const Driver *d) {
    int sgt = d->regs[COOLCONF] >> 16 & 0x7f;
    if (sgt > 63) sgt -= 128;
    int value = (d->state & TMC_STALLED ? SG2_STALLED : SG2_MOVING) + sgt * SG2_PER_SGT;
    return value > 0 ? value : 0;
}

static int sg4_result(const Driver *d) {
    return d->state & TMC_STALLED ? SG4_STALLED : SG4_MOVING;
}

// StallGuard4 works with StealthChop, StallGuard2 without. Both need a motor that is fast enough.
static int stall_detected(const Driver *d, uint32_t step) {
    if (d->distance < SG_DISTANCE) return 0;
    if (step > d->regs[TCOOLTHRS] || step < d->regs[THIGH] || step == TSTEP_MAX) return 0;
    if (stealthchop(d, step)) return sg4_result(d) < 2 * (int)(d->regs[SG4_THRS] & 0xff);
    return sg2_result(d) == 0;
}

static uint32_t read_register(Driver *d, int reg, int64_t now) {
    uint32_t step = tstep(d, now);
    int errors = d->state & (STATUS_SHORT | STATUS_OT);
    switch (reg) {
    case GSTAT:
        return d->regs[GSTAT] | (errors ? GSTAT_DRV_ERR : 0);
    case TSTEP:
        return step;
    case ADC_TEMP: {
        int temperature = d->state & STATUS_OT ? TEMPERATURE_ERROR
                          : d->state & STATUS_OTPW ? TEMPERATURE_WARNING : TEMPERATURE;
        return lrint(temperature * 7.7 + 2038);
    }
    case MSCURACT: {
        double angle = 2 * M_PI * (d->regs[MSCNT] + 0.5) / 1024;
        return ((uint32_t)lrint(247 * cos(angle)) & 0x1ff) << 16 | (lrint(247 * sin(angle)) & 0x1ff);
    }
    case SG4_RESULT:
        return step == TSTEP_MAX ? 0 : sg4_result(d);
    case DRV_STATUS: {
        uint32_t ihold = d->regs[IHOLD_IRUN] & 0x1f, irun = d->regs[IHOLD_IRUN] >> 8 & 0x1f;
        uint32_t status = d->state & (STATUS_SHORT | STATUS_OT | STATUS_OTPW | STATUS_OPEN_LOAD);
        if (step == TSTEP_MAX) return status | STATUS_STANDSTILL | ihold << 16;
        status |= irun << 16;
        if (stall_detected(d, step)) status |= STATUS_STALLGUARD;
        return status | (stealthchop(d, step) ? STATUS_STEALTH : (uint32_t)sg2_result(d));
    }
    default:
        return d->regs[reg];
    }
}

void tmc_transfer(int driver, uint8_t *data, int len, int state, int64_t now) {
    Driver *d = &drivers[driver];
    set_state(d, state);
    if (len != 5 || state & TMC_NO_ANSWER) {
        memset(data, 0, len);
        return;
    }
    int reg = data[0] & 0x7f, is_write = data[0] & 0x80;
    uint32_t value = (uint32_t)data[1] << 24 | data[2] << 16 | data[3] << 8 | data[4];
    data[0] = (read_register(d, GSTAT, now) & 3) | (tstep(d, now) == TSTEP_MAX) << 3;
    for (int i = 0; i < 4; i++) data[1 + i] = d->reply >> (24 - 8 * i);
    if (!is_write) {
        d->reply = read_register(d, reg, now);
        return;
    }
    d->reply = value;
    if (reg == GSTAT) d->regs[GSTAT] &= ~value;  // a 1 clears the flag
    else d->regs[reg] = value;
}

int tmc_step(int driver, int forward, int level, int64_t now) {
    Driver *d = &drivers[driver];
    if (!d->used) return level;  // no driver in the config
    if (!level && !(d->regs[CHOPCONF] & CHOPCONF_DEDGE)) return 0;
    if (d->state & (STATUS_SHORT | STATUS_OT)) return 0;  // it has switched the motor off
    int phase = 256 >> (d->regs[CHOPCONF] >> 24 & 0x0f);
    d->regs[MSCNT] = (d->regs[MSCNT] + (forward ? -phase : phase)) & 0x3ff;
    if (forward != d->forward || tstep(d, now) == TSTEP_MAX) d->distance = 0;
    if (d->distance < SG_DISTANCE) d->distance += phase;
    d->forward = forward;
    d->step_time = now - d->last_step;
    d->last_step = now;
    return 1;
}

int tmc_diag(int driver, int state, int64_t now) {
    Driver *d = &drivers[driver];
    set_state(d, state);
    return d->regs[GCONF] & GCONF_DIAG1_STALL && stall_detected(d, tstep(d, now));
}
