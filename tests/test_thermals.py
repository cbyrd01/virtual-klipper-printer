"""The thermal model on its own, without a container."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "printer_simulator"))
from printer_hardware import thermals


def test_heater_only_counts_the_time_it_was_on(monkeypatch):
    now = 0.0
    monkeypatch.setattr(thermals.time, "monotonic", lambda: now)
    mass = thermals.ThermalMass(
        mass_kg=1 / thermals.ThermalMass.SPECIFIC_HEAT_WATER,
        heating_power_watts=10,
        cooling_coefficient=0,
    )
    for _ in range(100):  # on for 10 % of 10 s
        now += 0.09
        mass.set_heater(True)
        now += 0.01
        mass.set_heater(False)
    assert mass.get() == pytest.approx(20 + 10 * 1.0)
