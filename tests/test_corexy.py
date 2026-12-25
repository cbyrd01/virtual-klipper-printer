"""CoreXY with four Z motors. Skipped unless the printer has PRINTER_PROFILE=corexy."""

import pytest
from conftest import wait_for


@pytest.fixture
def corexy(printer):
    if printer.status("configfile")["settings"]["printer"]["kinematics"] != "corexy":
        pytest.skip("needs PRINTER_PROFILE=corexy")
    return printer


def test_homing_goes_to_the_far_corner(corexy):
    corexy.gcode("M84\nG28 X Y")
    toolhead = corexy.status("toolhead")
    assert toolhead["homed_axes"] == "xy"
    assert toolhead["position"][:2] == pytest.approx([355, 364], abs=0.3)


def test_moves_end_at_the_endstops_again(corexy):
    """CoreXY moves both motors for each axis. A wrong model would shift the nozzle."""
    corexy.gcode("G28\nG90")
    for x, y in ((20, 20), (300, 40), (60, 300), (250, 250)):
        corexy.gcode(f"G1 X{x} Y{y} F12000")

    def endstops():
        states = corexy.get("/printer/query_endstops/status")
        return states["stepper_x"], states["stepper_y"]

    corexy.gcode("G1 X354.8 Y363.8 F12000\nM400")
    assert endstops() == ("open", "open")
    corexy.gcode("G1 X355 Y364\nM400")
    assert endstops() == ("TRIGGERED", "TRIGGERED")


def test_quad_gantry_level(corexy):
    # A new simulator starts with a crooked gantry
    corexy.post("/machine/services/restart", service="klipper")
    wait_for(lambda: corexy.state() != "ready", 20, "restart")
    wait_for(lambda: corexy.state() == "ready", 60, "ready")

    def mesh_range():
        corexy.gcode("BED_MESH_CALIBRATE PROFILE=qgl PROBE_COUNT=3,3", timeout=300)
        heights = [z for row in corexy.status("bed_mesh")["probed_matrix"] for z in row]
        corexy.gcode("BED_MESH_CLEAR")
        return max(heights) - min(heights)

    corexy.gcode("G28")
    assert not corexy.status("quad_gantry_level")["applied"]
    assert mesh_range() > 0.8
    corexy.gcode("QUAD_GANTRY_LEVEL", timeout=300)
    assert corexy.status("quad_gantry_level")["applied"]
    corexy.gcode("G28 Z")
    assert mesh_range() < 0.3
