#include <stdint.h>

extern int accel_measuring;  // nothing else has to be called while this is 0
void accel_step(int motor, int forward, int64_t now);
void accel_transfer(uint8_t *data, int len, int64_t now);
