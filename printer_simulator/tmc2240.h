#include <stdint.h>

#define TMC_COUNT 7

// Bits of the state that Python sends for each driver: these two, and the error bits of DRV_STATUS
#define TMC_RESET (1 << 0)      // lost its supply for a moment
#define TMC_NO_ANSWER (1 << 1)
#define TMC_STALLED (1 << 2)    // the motor is at the end of its axis

void tmc_transfer(int driver, uint8_t *data, int len, int state, int64_t now);
// Returns whether the motor makes a step when its step pin gets this level
int tmc_step(int driver, int forward, int level, int64_t now);
int tmc_diag(int driver, int state, int64_t now);
