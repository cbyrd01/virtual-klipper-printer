"""Optional parts of Moonraker. Start the printer with VKP_EXTRAS=spoolman,mqtt,notifier,timelapse."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import wait_for


@pytest.fixture
def needs(printer):
    def check(component):
        if component not in printer.get("/server/info")["components"]:
            pytest.skip(f"{component} is off, see VKP_EXTRAS")

    return check


def post(printer, endpoint, **body):
    data = json.dumps(body).encode()
    return printer.request("POST", endpoint, data, {"Content-Type": "application/json"})


def print_file(printer, tmp_path, gcode):
    path = tmp_path / "extras.gcode"
    path.write_text(gcode)
    printer.upload(path.name, path.read_bytes())
    printer.post("/printer/print/start", filename=path.name)


def test_spoolman_counts_the_extruded_filament(printer, needs):
    needs("spoolman")

    def spoolman(method, path, body=None):
        return post(printer, "/server/spoolman/proxy", request_method=method, path=path, body=body)

    wait_for(lambda: printer.get("/server/spoolman/status")["spoolman_connected"], 30, "Spoolman")
    filament = spoolman("POST", "/v1/filament", {"name": "PLA", "density": 1.24, "diameter": 1.75})
    spool = spoolman("POST", "/v1/spool", {"filament_id": filament["id"]})
    post(printer, "/server/spoolman/spool_id", spool_id=spool["id"])

    printer.gcode("M109 S200\nM83\nG1 E30 F300\nM400")

    def used():
        return spoolman("GET", f"/v1/spool/{spool['id']}")["used_length"]

    assert wait_for(used, 20, "used filament") == pytest.approx(30, abs=1)


def test_mqtt_has_the_status_of_klipper(printer, needs):
    needs("mqtt")
    message = post(
        printer, "/server/mqtt/subscribe", topic="virtual-printer/klipper/status", timeout=10
    )
    assert "extruder" in message["payload"]["status"]


def test_notifier_tells_about_a_print(printer, needs, tmp_path):
    needs("notifier")
    with ThreadPoolExecutor() as pool:
        message = pool.submit(
            post, printer, "/server/mqtt/subscribe", topic="notifications", timeout=30
        )
        print_file(printer, tmp_path, "G4 P2000\n")
        assert message.result()["payload"] == "started extras.gcode"
    wait_for(lambda: printer.status("print_stats")["state"] == "complete", 30, "end of the print")


def test_timelapse_makes_a_video(printer, needs, tmp_path):
    needs("timelapse")

    def videos():
        files = printer.get("/server/files/list", root="timelapse")
        return {(f["path"], f["modified"]) for f in files if f["path"].endswith(".mp4")}

    before = videos()
    print_file(printer, tmp_path, "G28\n" + "G4 P1000\nTIMELAPSE_TAKE_FRAME\n" * 5 + "G4 P1000\n")
    wait_for(lambda: videos() - before, 90, "video")
    # Five frames, and by default the video shows the last one five more times
    assert printer.get("/machine/timelapse/lastframeinfo")["framecount"] == 10
