"""TMC2240 drivers of the CoreXY printer. Skipped unless it has PRINTER_PROFILE=corexy."""

import json
import os
import re
import subprocess
import urllib.error
import urllib.request

import pytest
from conftest import wait_for

CONTROL_URL = os.environ.get("VKP_CONTROL_URL", "http://127.0.0.1:7126")
KINEMATICS = "addons/corexy_kinematics.cfg"
SENSORLESS = "[include corexy_sensorless.cfg]"


@pytest.fixture
def corexy(printer):
    if printer.status("configfile")["settings"]["printer"]["kinematics"] != "corexy":
        pytest.skip("needs PRINTER_PROFILE=corexy")
    return printer


def driver(printer, name="stepper_x"):
    return printer.status(f"tmc2240 {name}")


def console(printer, command):
    printer.gcode(command)
    messages = printer.get("/server/gcode_store", count=50)["gcode_store"]
    return "\n".join(m["message"] for m in messages)


@pytest.fixture
def fault():
    def request(method, path):
        url = f"{CONTROL_URL}/faults{path}"
        urllib.request.urlopen(urllib.request.Request(url, method=method), timeout=10).close()

    yield lambda name: request("POST", f"/{name}")
    request("DELETE", "")


def test_dump_tmc_has_the_settings(corexy):
    text = console(
        corexy, "SET_KINEMATIC_POSITION X=100 Y=100 Z=50\nM84\nDUMP_TMC STEPPER=stepper_y"
    )
    assert "version=0x40" in text
    assert re.search(r"CHOPCONF:.* mres=4\(16usteps\).* dedge=1", text)
    assert "adc_temp=0x0950(44.9C)" in text


def test_current(corexy):
    corexy.gcode("SET_TMC_CURRENT STEPPER=stepper_z CURRENT=0.6 HOLDCURRENT=0.3")
    status = driver(corexy, "stepper_z")
    assert status["run_current"] == pytest.approx(0.6, abs=0.02)
    assert status["hold_current"] == pytest.approx(0.3, abs=0.02)
    corexy.gcode("SET_TMC_CURRENT STEPPER=stepper_z CURRENT=0.8 HOLDCURRENT=0.8")


def test_driver_counts_the_steps(corexy):
    """Klipper compares the phase of the driver with its own position each time it homes."""
    corexy.gcode("G28 X Y")
    before = driver(corexy)["mcu_phase_offset"], driver(corexy, "stepper_y")["mcu_phase_offset"]
    corexy.gcode("G90\nG1 X20 Y30 F12000\nG1 X301.3 Y77.7\nG28 X Y")
    after = driver(corexy)["mcu_phase_offset"], driver(corexy, "stepper_y")["mcu_phase_offset"]
    assert None not in before
    assert after == before


@pytest.mark.parametrize(
    "name, text",
    [("overheated", "OvertempError"), ("short", "ShortToGND_A"), ("reset", "reset=1(Reset)")],
)
def test_error_shuts_down(corexy, fault, name, text):
    corexy.gcode("SET_KINEMATIC_POSITION X=100 Y=100 Z=50\nG91\nG1 X10 F6000\nM400")
    fault(f"driver_x/{name}")
    wait_for(lambda: corexy.state() == "shutdown", 10, "shutdown")
    message = corexy.get("/printer/info")["state_message"]
    assert "TMC 'stepper_x' reports error" in message
    assert text in message


@pytest.mark.parametrize("name, flag", [("hot", "otpw"), ("open_load", "ola")])
def test_warning_is_in_the_status(corexy, fault, name, flag):
    corexy.gcode("SET_KINEMATIC_POSITION X=100 Y=100 Z=50\nG91\nG1 Y10 F6000\nM400")
    fault(f"driver_y/{name}")
    wait_for(lambda: flag in (driver(corexy, "stepper_y")["drv_status"] or {}), 5, flag)
    assert corexy.state() == "ready"


def test_no_answer(corexy, fault):
    fault("driver_extruder/silent")
    with pytest.raises(urllib.error.HTTPError) as error:
        corexy.gcode("SET_TMC_CURRENT STEPPER=extruder CURRENT=0.4")
    assert "Unable to write tmc spi 'extruder'" in error.value.read().decode()


@pytest.fixture
def sensorless(corexy):
    """The printer with StallGuard for X and Y instead of the endstop switches."""

    def switch(old, new):
        url = f"{corexy.url}/server/files/config/{KINEMATICS}"
        with corexy.opener.open(url, timeout=10) as response:
            config = response.read().decode()
        assert old in config
        folder, _, name = KINEMATICS.rpartition("/")
        corexy.upload(name, config.replace(old, new).encode(), root="config", path=folder)
        corexy.post("/printer/firmware_restart")
        wait_for(lambda: corexy.state() != "ready", 20, "restart")
        wait_for(lambda: corexy.state() == "ready", 60, "ready")

    switch(f"#{SENSORLESS}", SENSORLESS)
    yield corexy
    # The end of the axes is behind the switches. Homing with them has to start in front of them.
    corexy.gcode("SET_KINEMATIC_POSITION X=100 Y=100 Z=50\nG91\nG1 X-20 Y-20 F6000\nG90\nM400")
    switch(SENSORLESS, f"#{SENSORLESS}")


def test_sensorless_homing(sensorless):
    def real_position():
        name = os.environ.get("VKP_NAME", "vkp-printer")
        command = ["docker", "exec", name, "cat", "printer_data/printer_state.json"]
        state = subprocess.run(command, capture_output=True, text=True, check=True).stdout
        return [json.loads(state)["axes"][axis]["position"] for axis in "xy"]

    for _ in range(3):
        sensorless.gcode("G28 X Y\nG90\nG1 X100 Y120 F12000\nM400", timeout=120)
        # The simulator writes its state while something moves, up to 0.2 s late
        sensorless.gcode("G1 X100.1 F60\nG1 X100\nM400")
        assert real_position() == pytest.approx([100, 120], abs=0.3)


def test_stallguard_can_be_too_insensitive(sensorless):
    sensorless.gcode("G28 X Y\nG1 X300 F6000\nSET_TMC_FIELD STEPPER=stepper_x FIELD=sgt VALUE=10")
    with pytest.raises(urllib.error.HTTPError) as error:
        sensorless.gcode("G28 X")
    assert "No trigger on stepper_x" in error.value.read().decode()
