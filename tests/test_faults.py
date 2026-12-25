"""Faults on demand. Klipper and Moonraker have to notice each one themselves."""

import json
import os
import time
import urllib.error
import urllib.request

import pytest
from conftest import wait_for

URL = os.environ.get("VKP_CONTROL_URL", "http://127.0.0.1:7126") + "/faults"


def request(method, path=""):
    with urllib.request.urlopen(urllib.request.Request(URL + path, method=method), timeout=30) as r:
        return json.load(r)["result"]


@pytest.fixture
def cause(printer):
    yield lambda fault: request("POST", "/" + fault)
    request("DELETE")
    wait_for(lambda: printer.state() != "unreachable", 30, "Moonraker")
    if printer.state() != "ready":
        printer.post("/printer/firmware_restart")
        wait_for(lambda: printer.state() == "ready", 30, "ready")


def message(printer):
    return printer.get("/printer/info")["state_message"]


def test_unknown_fault_is_refused():
    with pytest.raises(urllib.error.HTTPError) as error:
        request("POST", "/extruder_sensor/on_fire")
    assert error.value.code == 404
    assert request("GET")["extruder_sensor"]["active"] is None


@pytest.mark.parametrize("heater", ["extruder", "heater_bed"])
@pytest.mark.parametrize("mode", ["open", "short"])
def test_sensor_fault(printer, cause, heater, mode):
    cause(f"{heater}_sensor/{mode}")
    wait_for(lambda: printer.state() == "shutdown", 10, "shutdown")
    assert "ADC out of range" in message(printer)


def test_dead_heater(printer, cause):
    cause("extruder_heater/dead")
    printer.gcode("M104 S200")
    wait_for(lambda: printer.state() == "shutdown", 60, "shutdown")
    assert "Heater extruder not heating at expected rate" in message(printer)


def test_heater_stuck_on(printer, cause):
    cause("extruder_heater/stuck_on")
    wait_for(lambda: printer.status("extruder")["temperature"] > 100, 60, "heating without target")
    assert printer.status("extruder")["target"] == 0
    wait_for(lambda: printer.state() == "shutdown", 120, "shutdown")
    assert "ADC out of range" in message(printer)


def test_endstop_never_triggers(printer, cause):
    cause("endstop_x/open")
    with pytest.raises(urllib.error.HTTPError) as error:
        printer.gcode("G28 X")
    assert "No trigger on stepper_x after full movement" in error.value.read().decode()


def test_filament_runout_pauses_the_print(printer, cause, tmp_path):
    lines = [
        "G28",
        "M104 S60",
        "TEMPERATURE_WAIT SENSOR=extruder MINIMUM=58",
        "G90",
        "M83",
        "G1 Z5 F600",
    ]
    lines += [f"G1 X{20 + i % 2 * 50} Y20 E2 F1500" for i in range(200)]
    gcode = tmp_path / "runout.gcode"
    gcode.write_text("\n".join(lines) + "\n")
    printer.upload(gcode.name, gcode.read_bytes())
    printer.post("/printer/print/start", filename=gcode.name)
    stats = lambda: printer.status("print_stats")  # noqa: E731
    wait_for(lambda: stats()["filament_used"] > 30, 120, "extruding")
    assert stats()["state"] == "printing"
    cause("filament/runout")
    wait_for(lambda: stats()["state"] == "paused", 30, "pause")
    assert not printer.status("filament_motion_sensor runout_sensor")["filament_detected"]


def test_stalled_fan(printer, cause):
    printer.gcode("M106 S255")
    fan = lambda: printer.status("fan")  # noqa: E731
    wait_for(lambda: fan()["rpm"] > 4500, 15, "full speed")
    cause("fan/stalled")
    wait_for(lambda: fan()["rpm"] == 0, 15, "standstill")
    assert fan()["speed"] == 1
    printer.gcode("M107")


def test_mcu_hangs(printer, cause):
    cause("mcu/hang")
    wait_for(lambda: printer.state() == "shutdown", 20, "shutdown")
    assert "Lost communication with MCU 'mcu'" in message(printer)


def test_klipper_shutdown_and_stop(printer, cause):
    cause("klipper/shutdown")
    wait_for(lambda: printer.state() == "shutdown", 5, "shutdown")
    cause("klipper/stopped")
    wait_for(lambda: not printer.get("/server/info")["klippy_connected"], 10, "disconnect")


def test_moonraker_slow_hanging_and_stopped(printer, cause):
    cause("moonraker/slow")
    times = []
    for _ in range(4):
        start = time.monotonic()
        printer.get("/server/info")
        times.append(time.monotonic() - start)
    assert max(times) > 0.5
    cause("moonraker/hang")
    with pytest.raises(TimeoutError):
        printer.get("/server/info", timeout=3)
    cause("moonraker/stopped")
    with pytest.raises(OSError):
        printer.get("/server/info", timeout=3)
