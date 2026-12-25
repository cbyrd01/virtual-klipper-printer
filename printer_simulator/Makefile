# gcc -shared -fPIC -o hardware_bridge_hook.so hardware_bridge_hook.c -ldl

# This Makefile is used to build the hardware_bridge_hook shared library, which simulates the hardware interface for testing purposes.
CC = gcc
CFLAGS = -shared -fPIC -O2 -Wall -Wextra
LDFLAGS = -ldl -lm
TARGET = hardware_bridge_hook.so
SRCS = hardware_bridge_hook.c accelerometer.c tmc2240.c

.PHONY: all clean lint format typecheck

all: $(TARGET)

$(TARGET): $(SRCS) accelerometer.h tmc2240.h
	$(CC) $(CFLAGS) -o $@ $(SRCS) $(LDFLAGS)

clean:
	rm -f $(TARGET)

lint:
	ruff check --config pyproject.toml .

format:
	ruff format --config pyproject.toml .

typecheck:
	mypy --config-file pyproject.toml .
