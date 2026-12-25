"""Faults of the programs around the hardware: MCU, Klipper and Moonraker."""

import json
import os
import signal
import socket
import subprocess
import threading
from pathlib import Path

KLIPPY_SOCKET = "/home/printer/printer_data/comms/klippy.sock"


def send_signal(program: str, signum: int) -> None:
    """Send a signal to the processes whose command line contains program."""
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = cmdline.read_bytes().split(b"\0")
            if any(arg.endswith(program.encode()) for arg in args[:2]):
                os.kill(int(cmdline.parent.name), signum)
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue  # it has ended, or it is the sudo that started it


def supervisorctl(action: str, program: str) -> None:
    subprocess.run(["sudo", "/usr/bin/supervisorctl", action, program], check=False)


class McuFault:
    """hang: the MCU stops answering, like an unplugged USB cable. Needs FIRMWARE_RESTART after."""

    MODES = ("hang",)

    def set_fault(self, mode: str | None) -> None:
        send_signal("/klipper.elf", signal.SIGSTOP if mode else signal.SIGCONT)


class KlipperFault:
    """shutdown: Klipper's own emergency stop. stopped: the Klipper host process is gone."""

    MODES = ("shutdown", "stopped")

    def set_fault(self, mode: str | None) -> None:
        if mode == "shutdown":
            with socket.socket(socket.AF_UNIX) as klippy:
                klippy.settimeout(5)
                klippy.connect(KLIPPY_SOCKET)
                klippy.sendall(json.dumps({"id": 1, "method": "emergency_stop"}).encode() + b"\x03")
                klippy.recv(4096)
        else:
            supervisorctl("stop" if mode else "start", "klipper_klippy")


class MoonrakerFault:
    """
    stopped: connections fail. hang: they are accepted but nobody answers.
    slow: Moonraker only runs for a moment every SLOW_SECONDS, so each answer takes up to that long.
    """

    MODES = ("stopped", "hang", "slow")
    SLOW_SECONDS = 2.0

    def __init__(self) -> None:
        self._slow_ends = threading.Event()
        self._slow: threading.Thread | None = None

    def _run_slowly(self) -> None:
        while not self._slow_ends.is_set():
            send_signal("/moonraker.py", signal.SIGSTOP)
            self._slow_ends.wait(self.SLOW_SECONDS)
            send_signal("/moonraker.py", signal.SIGCONT)
            self._slow_ends.wait(0.05)

    def set_fault(self, mode: str | None) -> None:
        if self._slow:
            self._slow_ends.set()
            self._slow.join()
            self._slow = None
        send_signal("/moonraker.py", signal.SIGCONT)
        if mode == "stopped":
            supervisorctl("stop", "moonraker")
        else:
            supervisorctl("start", "moonraker")
        if mode == "hang":
            send_signal("/moonraker.py", signal.SIGSTOP)
        elif mode == "slow":
            self._slow_ends.clear()
            self._slow = threading.Thread(target=self._run_slowly, daemon=True)
            self._slow.start()
