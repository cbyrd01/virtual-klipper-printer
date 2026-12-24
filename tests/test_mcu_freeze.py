"""Freeze the MCU process for 20 ms at a time while the printer drives a curve.

A busy host or a VM does the same to it now and then. Klipper checks for late steps where moves
join, so many short moves show the problem best. Needs a running container and only the standard
library:

    python3 tests/test_mcu_freeze.py [container] [moonraker url]
"""

import json
import math
import subprocess
import sys
import urllib.error
import urllib.request

CONTAINER = sys.argv[1] if len(sys.argv) > 1 else "printer"
URL = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:7125"

FREEZE = """
import os, signal, time
from pathlib import Path
pid = next(int(p.parent.name) for p in Path("/proc").glob("[0-9]*/comm")
           if p.read_text().strip() == "klipper.elf")
for _ in range(60):
    os.kill(pid, signal.SIGSTOP)
    time.sleep(0.02)
    os.kill(pid, signal.SIGCONT)
    time.sleep(0.3)
"""


def gcode(script):
    request = urllib.request.Request(
        f"{URL}/printer/gcode/script",
        json.dumps({"script": script}).encode(),
        {"Content-Type": "application/json"},
    )
    urllib.request.urlopen(request, timeout=180).close()


def printer_info():
    with urllib.request.urlopen(f"{URL}/printer/info", timeout=10) as response:
        return json.load(response)["result"]


gcode("G28\nG90\nG1 X150 Y110 Z5 F6000\nM400")
points = [(110 + 40 * math.cos(i / 20), 110 + 40 * math.sin(i / 20)) for i in range(700)]
curve = "\n".join(f"G1 X{x:.3f} Y{y:.3f} F3000" for x, y in points)
with subprocess.Popen(["docker", "exec", CONTAINER, "python3", "-c", FREEZE]) as freeze:
    try:
        gcode(curve + "\nM400")
    except urllib.error.HTTPError:
        pass  # Klipper has shut down, the state below says why
if freeze.returncode:
    sys.exit("could not freeze the MCU")
info = printer_info()
if info["state"] != "ready":
    sys.exit("FAILED: " + info["state_message"].splitlines()[0])
print("passed")
