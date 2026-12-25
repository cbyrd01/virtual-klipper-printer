"""Noise, fans and extrusion. The first tests need no container."""

import statistics
import sys
import time
from pathlib import Path

import pytest
from conftest import wait_for

sys.path.insert(0, str(Path(__file__).parents[1] / "printer_simulator"))
from printer_hardware import thermals


@pytest.fixture
def clock(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(thermals.time, "monotonic", lambda: now[0])
    return now


def test_noise_repeats_with_the_same_seed(clock):
    def samples(seed):
        clock[0] = 0.0
        noise = thermals.SensorNoise(seed, "extruder")
        values = []
        for _ in range(1000):
            clock[0] += 0.05
            values.append(noise.get())
        return values

    assert samples("1") == samples("1") != samples("2")
    assert statistics.stdev(samples("1")) == pytest.approx(0.1, rel=0.1)


def test_fan_and_filament_cool_the_nozzle(clock):
    def after_10_s(air_flow, mm_per_second):
        clock[0] = 0.0
        mass = thermals.ThermalMass(0.005, 100, initial_temp=200, air_flow=lambda: air_flow)
        for _ in range(1000):
            clock[0] += 0.01
            mass.extrude(mm_per_second * 0.01)
        return mass.get()

    assert after_10_s(0, 0) > after_10_s(1, 0) + 2
    assert after_10_s(0, 0) > after_10_s(0, 5) + 1


def test_temperature_is_noisy_but_right(printer):
    wait_for(lambda: printer.status("heater_bed")["temperature"] > 0, 5, "first reading")
    values = []
    for _ in range(30):
        values.append(printer.status("heater_bed")["temperature"])
        time.sleep(0.35)
    assert len(set(values)) > 3
    assert max(values) - min(values) < 1.5


def test_fan_speed(printer):
    rpm = lambda: printer.status("fan")["rpm"]  # noqa: E731
    for power, expected in ((255, 5000), (128, 2500), (0, 0)):
        printer.gcode(f"M106 S{power}")
        wait_for(lambda: abs(rpm() - expected) < 200, 15, f"{expected} rpm")  # noqa: B023
