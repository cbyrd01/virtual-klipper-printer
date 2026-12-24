"""Freeze the MCU process again and again, like a busy host does. Runs inside the container.

Usage: python3 stall_mcu.py <milliseconds> <times> <seconds between>
"""

import os
import signal
import sys
import time
from pathlib import Path

milliseconds, times, pause = (float(arg) for arg in sys.argv[1:4])
pid = next(
    int(comm.parent.name)
    for comm in Path("/proc").glob("[0-9]*/comm")
    if comm.read_text().strip() == "klipper.elf"
)
for _ in range(int(times)):
    os.kill(pid, signal.SIGSTOP)
    time.sleep(milliseconds / 1000)
    os.kill(pid, signal.SIGCONT)
    time.sleep(pause)
