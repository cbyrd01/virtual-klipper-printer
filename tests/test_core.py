"""Motion, heating, printing and restarts."""

import time

import pytest
from conftest import GCODE_DIR, wait_for


def test_homing(printer):
    printer.gcode("G28")
    toolhead = printer.status("toolhead")
    assert toolhead["homed_axes"] == "xyz"
    if printer.status("configfile")["settings"]["printer"]["kinematics"] == "cartesian":
        assert toolhead["position"][:3] == pytest.approx([0, 0, 0], abs=0.3)


def test_moves_take_the_planned_time(printer):
    """The MCU runs in real time. simulavr doesn't, which caused "Timer too close"."""
    printer.gcode("G28\nG90\nG1 X10 Y10 Z5 F6000\nM400")
    start = time.monotonic()
    printer.gcode("G1 X210 F1200\nG1 X10 F1200\nM400")  # 400 mm at 20 mm/s and some ramps
    assert time.monotonic() - start == pytest.approx(20.5, abs=1.5)
    assert printer.state() == "ready"


def test_fast_moves_on_all_axes(printer):
    printer.gcode("G28\nG90")
    corners = ("X210 Y210 Z20", "X10 Y210 Z5", "X210 Y10 Z20", "X10 Y10 Z5")
    printer.gcode("\n".join(f"G1 {corner} F18000" for corner in corners * 3) + "\nM400", 300)
    assert printer.status("toolhead")["position"][:3] == pytest.approx([10, 10, 5])
    assert printer.state() == "ready"


@pytest.mark.parametrize(
    ("heater", "command"), [("extruder", "M104 S60"), ("heater_bed", "M140 S40")]
)
def test_heating_and_cooling(printer, heater, command):
    target = float(command.split("S")[1])
    printer.gcode(command)
    assert printer.status(heater)["target"] == target
    wait_for(lambda: printer.status(heater)["temperature"] >= target - 1, 120, "target")
    printer.gcode("TURN_OFF_HEATERS")
    peak = printer.status(heater)["temperature"]
    wait_for(lambda: printer.status(heater)["temperature"] < peak - 3, 120, "cooling")


def test_pause_resume_and_cancel(printer):
    def print_state():
        return printer.status("print_stats")["state"]

    def file_position():
        return printer.status("virtual_sdcard")["file_position"]

    printer.upload("part.gcode", (GCODE_DIR / "part.gcode").read_bytes())
    printer.post("/printer/print/start", filename="part.gcode")
    wait_for(lambda: print_state() == "printing", 10, "printing")
    wait_for(lambda: printer.status("print_stats")["filament_used"] > 5, 240, "extruding")
    printer.post("/printer/print/pause")
    assert print_state() == "paused"
    paused_at = file_position()
    time.sleep(2)
    assert file_position() == paused_at
    printer.post("/printer/print/resume")
    assert print_state() == "printing"
    wait_for(lambda: file_position() > paused_at, 60, "progress after resuming")
    printer.post("/printer/print/cancel")
    assert print_state() == "cancelled"
    job = printer.get("/server/history/list", limit=1)["jobs"][0]
    assert (job["filename"], job["status"]) == ("part.gcode", "cancelled")


@pytest.mark.slow
def test_full_print(printer):
    printer.upload("part.gcode", (GCODE_DIR / "part.gcode").read_bytes())
    printer.post("/printer/print/start", filename="part.gcode")

    def finished():
        stats = printer.status("print_stats")
        assert stats["state"] in ("printing", "complete"), stats
        return stats["state"] == "complete"

    wait_for(finished, 3600, "end of the print")
    assert printer.status("print_stats")["filament_used"] > 100


def test_firmware_restart(printer):
    printer.post("/printer/firmware_restart")
    wait_for(lambda: printer.state() != "ready", 10, "restart")
    wait_for(lambda: printer.state() == "ready", 30, "ready")
    printer.gcode("G28")


def test_emergency_stop_and_recovery(printer):
    printer.gcode("G28")
    printer.post("/printer/emergency_stop")
    wait_for(lambda: printer.state() == "shutdown", 5, "shutdown")
    printer.post("/printer/firmware_restart")
    wait_for(lambda: printer.state() == "ready", 30, "ready")
    printer.gcode("G28")


def test_klipper_service_restart(printer):
    printer.post("/machine/services/restart", service="klipper")
    wait_for(lambda: printer.state() != "ready", 15, "restart")
    wait_for(lambda: printer.state() == "ready", 60, "ready")
    printer.gcode("G28")


def test_moonraker_restart(printer):
    printer.post("/server/restart")
    time.sleep(1)
    wait_for(lambda: printer.state() == "ready", 30, "Moonraker with Klipper connected")


def test_service_states(printer):
    services = printer.get("/machine/system_info")["system_info"]["service_state"]
    assert set(services) >= {"klipper", "klipper_mcu", "moonraker", "webcamd"}
    for name, state in services.items():
        assert state == {"active_state": "active", "sub_state": "running"}, name
