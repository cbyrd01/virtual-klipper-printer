"""The printer survives a host that doesn't run the MCU in time."""

import math
import os
import subprocess
from pathlib import Path

CONTAINER = os.environ.get("VKP_NAME", "vkp-printer")
SCRIPT = Path(__file__).parent / "stall_mcu.py"


def test_mcu_stalls_during_a_curve(printer):
    """Klipper checks for late steps where moves join, so many short moves show it best."""
    printer.gcode("G28\nG90\nG1 X150 Y110 Z5 F6000\nM400")
    angles = [i / 20 for i in range(700)]
    circle = [f"G1 X{110 + 40 * math.cos(a):.3f} Y{110 + 40 * math.sin(a):.3f}" for a in angles]

    # 5 ms, 100 times, 0.1 s apart
    freeze = ["docker", "exec", CONTAINER, "python3", "-c", SCRIPT.read_text(), "5", "100", "0.1"]
    with subprocess.Popen(freeze, stderr=subprocess.PIPE, text=True) as stalls:
        printer.gcode("G1 F3000\n" + "\n".join(circle) + "\nM400")
        _, errors = stalls.communicate(timeout=60)
    assert stalls.returncode == 0, errors
    assert printer.state() == "ready"
