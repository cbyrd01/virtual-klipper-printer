"""The accelerometer of the CoreXY printer. Skipped unless it has PRINTER_PROFILE=corexy."""

import os
import re
import subprocess

import pytest

# Made-up resonances of the toolhead, see accelerometer.c
RESONANCE_HZ = {"X": 58, "Y": 42}


@pytest.fixture
def corexy(printer):
    if printer.status("configfile")["settings"]["printer"]["kinematics"] != "corexy":
        pytest.skip("needs PRINTER_PROFILE=corexy")
    yield printer
    printer.gcode("SET_INPUT_SHAPER SHAPER_FREQ_X=50 SHAPER_FREQ_Y=40 SHAPER_TYPE=mzv")


def answer(printer, command, pattern):
    """What Klipper prints for a command. The console has the text, the API only says ok."""
    printer.gcode(command, timeout=300)
    messages = printer.get("/server/gcode_store", count=100)["gcode_store"]
    text = "\n".join(m["message"] for m in messages)
    return re.findall(pattern, text)[-1]


def test_accelerometer_measures_gravity(corexy):
    values = answer(corexy, "ACCELEROMETER_QUERY", r"values \(x, y, z\): (.*)")
    assert [float(v) for v in values.split(",")] == pytest.approx([0, 0, 9807], abs=300)


@pytest.mark.parametrize("axis", "XY")
def test_shaper_calibrate_finds_the_resonance(corexy, axis):
    corexy.gcode("G28", timeout=120)
    command = f"SHAPER_CALIBRATE AXIS={axis} FREQ_START=25 FREQ_END=90 HZ_PER_SEC=2"
    shaper, frequency = answer(
        corexy, command, rf"shaper_type_{axis.lower()} = (\w+), \S+ = ([\d.]+) Hz"
    )
    assert shaper in ("zv", "mzv")
    assert float(frequency) == pytest.approx(RESONANCE_HZ[axis], abs=4)


def test_input_shaper_reduces_the_vibration(corexy):
    """The vibration comes from the steps that the MCU sends, so the shaper has to work on it."""
    name = os.environ.get("VKP_NAME", "vkp-printer")
    corexy.gcode("G28\nG90\nG1 X100 Y180 F12000", timeout=120)

    def peak(shaper_freq):
        corexy.gcode(
            f"SET_INPUT_SHAPER SHAPER_TYPE_X=mzv SHAPER_FREQ_X={shaper_freq}\n"
            "ACCELEROMETER_MEASURE\nG1 X200 F12000\nG1 X100\nM400\n"
            "ACCELEROMETER_MEASURE NAME=test"
        )
        # Klipper writes the file in the background
        script = "sleep 2; cat /tmp/adxl345-test.csv; rm /tmp/adxl345-test.csv"
        command = ["docker", "exec", name, "sh", "-c", script]
        lines = subprocess.run(command, capture_output=True, text=True, check=True).stdout
        values = [float(line.split(",")[1]) for line in lines.splitlines()[1:]]
        # The mean of 2.5 ms, as single motor steps are visible in the values too
        return max(abs(sum(values[i : i + 8])) / 8 for i in range(len(values) - 8))

    # Without a shaper the first peak is 1.8 times the acceleration of the move
    acceleration = corexy.status("toolhead")["max_accel"]
    assert peak(0) > 1.6 * acceleration
    assert peak(RESONANCE_HZ["X"]) < 1.35 * acceleration
