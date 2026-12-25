"""The example config works with the commands that need more than hardware."""

import urllib.error

from conftest import wait_for


def test_save_config_after_pid_calibrate(printer):
    def saved_kp():
        return printer.status("configfile")["settings"]["extruder"]["pid_kp"]

    before = saved_kp()
    printer.gcode("PID_CALIBRATE HEATER=extruder TARGET=120")
    printer.gcode("SAVE_CONFIG")
    wait_for(lambda: printer.state() == "ready", 30, "restart with the saved config")
    assert saved_kp() != before


def test_webcam_and_power_device(printer):
    webcams = printer.get("/server/webcams/list")["webcams"]
    assert [webcam["name"] for webcam in webcams] == ["printer"]

    def switch(action):
        try:
            printer.post("/machine/device_power/device", device="output_pin", action=action)
        except urllib.error.HTTPError:
            return False  # Moonraker needs a moment after a Klipper restart
        return True

    for action, value in (("off", 0), ("on", 1)):
        wait_for(lambda: switch(action), 20, action)  # noqa: B023
        assert printer.status("output_pin output_pin")["value"] == value
