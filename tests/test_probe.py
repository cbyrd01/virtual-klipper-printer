"""The probe finds the made-up shape of the bed. Works with each PRINTER_PROFILE."""

import sys
import urllib.error
from pathlib import Path

import pytest
from test_faults import cause  # noqa: F401

sys.path.insert(0, str(Path(__file__).parents[1] / "printer_simulator"))
from printer_hardware.bed import Bed


def flat(rows):
    return [z for row in rows for z in row]


def test_mesh_has_the_shape_of_the_bed(printer):
    printer.gcode("G28")
    if "quad_gantry_level" in printer.status("configfile")["settings"]:
        printer.gcode("QUAD_GANTRY_LEVEL", timeout=300)
        printer.gcode("G28 Z")
    printer.gcode("BED_MESH_CALIBRATE PROFILE=test", timeout=300)
    mesh = printer.status("bed_mesh")
    printer.gcode("BED_MESH_CLEAR")  # it would change the Z of other tests
    assert mesh["profile_name"] == "test"
    rows = mesh["probed_matrix"]
    (x0, y0), (x1, y1) = mesh["mesh_min"], mesh["mesh_max"]
    bed = [
        [
            Bed().height(x0 + (x1 - x0) * i / (len(row) - 1), y0 + (y1 - y0) * j / (len(rows) - 1))
            for i in range(len(row))
        ]
        for j, row in enumerate(rows)
    ]
    # A gantry that QUAD_GANTRY_LEVEL has aligned with the bed takes the tilt and the twist out:
    # what is left in both is the bow
    middle = len(rows) // 2
    bow = [row[0] + row[-1] - 2 * row[middle] for row in (rows[middle], bed[middle])]
    assert bow[0] == pytest.approx(bow[1], abs=0.02)
    if printer.status("configfile")["settings"]["printer"]["kinematics"] == "cartesian":
        assert flat(rows) == pytest.approx(flat(bed), abs=0.02)


def test_probe_accuracy(printer):
    printer.gcode("G28\nG1 X100 Y100 Z5 F6000")
    printer.gcode("PROBE_ACCURACY SAMPLES=10")
    store = printer.get("/server/gcode_store", count=1000)["gcode_store"]
    results = [e["message"] for e in store if "probe accuracy results" in e["message"]]
    deviation = float(results[-1].rsplit("standard deviation ", 1)[1])
    assert 0 < deviation < 0.01


def test_probe_faults(printer, cause):  # noqa: F811
    printer.gcode("G28\nG1 X100 Y100 Z5 F6000")
    for mode, message in (
        ("open", "No trigger on probe after full movement"),
        ("triggered", "Probe triggered prior to movement"),
    ):
        cause(f"probe/{mode}")
        with pytest.raises(urllib.error.HTTPError) as error:
            printer.gcode("PROBE")
        assert message in error.value.read().decode()
