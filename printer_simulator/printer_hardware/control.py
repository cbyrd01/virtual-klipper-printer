"""HTTP interface that causes faults on demand. It is separate from Moonraker's API."""

import json
import threading
from collections.abc import Callable, Iterable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SetFault = Callable[[str | None], None]


class Control:
    """
    GET    /faults                  every fault with its modes and the active one
    POST   /faults/<name>/<mode>    cause a fault
    DELETE /faults/<name>           end it
    DELETE /faults                  end all
    """

    def __init__(self, port: int = 7126):
        self.port = port
        self.faults: dict[str, tuple[SetFault, tuple[str, ...]]] = {}
        self.active: dict[str, str] = {}
        self.lock = threading.Lock()

    def add(self, name: str, set_fault: SetFault, modes: Iterable[str]) -> None:
        self.faults[name] = (set_fault, tuple(modes))

    def list(self) -> dict[str, dict[str, object]]:
        return {
            name: {"active": self.active.get(name), "modes": modes}
            for name, (_, modes) in self.faults.items()
        }

    def cause(self, name: str, mode: str) -> None:
        set_fault, modes = self.faults[name]
        if mode not in modes:
            raise KeyError(mode)
        with self.lock:
            set_fault(mode)
            self.active[name] = mode

    def end(self, names: Iterable[str]) -> None:
        with self.lock:
            for name in names:
                set_fault, _ = self.faults[name]
                if self.active.pop(name, None):
                    set_fault(None)

    def start(self) -> None:
        control = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self, action: Callable[[list[str]], None]) -> None:
                path = self.path.strip("/").split("/")
                code = 200
                try:
                    if path[0] != "faults":
                        raise KeyError(self.path)
                    action(path[1:])
                    result: object = {"result": control.list()}
                except (KeyError, ValueError):
                    code = 404
                    result = {"error": f"unknown: {self.path}", "faults": control.list()}
                except OSError as e:
                    code = 500
                    result = {"error": str(e)}
                body = json.dumps(result, indent=2).encode() + b"\n"
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                self._answer(lambda path: None)

            def do_POST(self) -> None:
                def cause(path: list[str]) -> None:
                    name, mode = path
                    control.cause(name, mode)

                self._answer(cause)

            def do_DELETE(self) -> None:
                self._answer(lambda path: control.end(path or list(control.active)))

            def log_message(self, format: str, *args: object) -> None:
                print(f"[control] {format % args}", flush=True)

        server = ThreadingHTTPServer(("0.0.0.0", self.port), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
