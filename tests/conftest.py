"""Tests that run against a live virtual printer.

They move, heat, print, stop and restart it. The address comes from VKP_URL only, so that a
MOONRAKER_URL set for a real printer is never used.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import pytest

URL = os.environ.get("VKP_URL", "http://127.0.0.1:7125")
GCODE_DIR = Path(__file__).parent / "gcode"


class Printer:
    """A few Moonraker calls, without a client library as the client is what gets tested here."""

    def __init__(self, url: str):
        self.url = url
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, method, path, data=None, headers=None, timeout=120, **query):
        url = self.url + path + ("?" + urllib.parse.urlencode(query) if query else "")
        request = urllib.request.Request(url, data=data, method=method, headers=headers or {})
        with self.opener.open(request, timeout=timeout) as response:
            return json.load(response)["result"] if response.status == 200 else None

    def get(self, path, **query):
        return self.request("GET", path, **query)

    def post(self, path, **query):
        return self.request("POST", path, **query)

    def gcode(self, script, timeout=120):
        return self.request("POST", "/printer/gcode/script", script=script, timeout=timeout)

    def status(self, name):
        """The status of one Klipper object, for example "toolhead"."""
        return self.get("/printer/objects/query", **{name: ""})["status"][name]

    def state(self):
        try:
            return self.get("/printer/info", timeout=5)["state"]
        except (OSError, urllib.error.HTTPError):
            return "unreachable"

    def upload(self, name: str, content: bytes, **fields):
        """Upload a print file, or another one with root="config" and path="folder"."""
        boundary = uuid.uuid4().hex
        parts = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
            for key, value in fields.items()
        ]
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="file"; filename="{name}"\r\n\r\n'
        )
        body = "".join(parts).encode() + content + f"\r\n--{boundary}--\r\n".encode()
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        self.request("POST", "/server/files/upload", data=body, headers=headers)


def wait_for(check, timeout, what):
    """Return the first true value of check(), or fail after timeout seconds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.25)
    pytest.fail(f"{what}: not reached within {timeout} s")


@pytest.fixture
def printer():
    """A printer that is ready before each test, and idle and cold after it."""
    p = Printer(URL)
    if p.state() in ("shutdown", "error"):
        p.post("/printer/firmware_restart")
    wait_for(lambda: p.state() == "ready", 60, "printer ready")
    yield p
    if p.state() == "ready":
        if p.status("print_stats")["state"] in ("printing", "paused"):
            p.post("/printer/print/cancel")
        p.gcode("TURN_OFF_HEATERS")
