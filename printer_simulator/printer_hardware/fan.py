import math
import time

from .pin_handler import PinHandler


class Fan(PinHandler):
    """
    Simulates a fan with a tachometer. Klipper switches the fan pin for PWM, and the inertia of the
    fan turns that into a speed. A stalled fan has power but doesn't turn.
    """

    MAX_RPM = 5000
    INERTIA_SECONDS = 0.5
    EDGES_PER_TURN = 4  # tachometer_ppr: 2

    def __init__(self, name: str, pin: str, tachometer_pin: str | None = None):
        self.name = name
        self.pin = pin
        self.tachometer_pin = tachometer_pin
        self.on = False
        self.stalled = False
        self._speed = 0.0
        self._time = time.monotonic()

    def get_name(self) -> str:
        return self.name

    def speed(self) -> float:
        """The speed now, from 0 to 1."""
        now = time.monotonic()
        target = 1.0 if self.on and not self.stalled else 0.0
        self._speed += (target - self._speed) * -math.expm1(
            (self._time - now) / self.INERTIA_SECONDS
        )
        self._time = now
        return self._speed

    def set_fault(self, mode: str | None) -> None:
        self.speed()
        self.stalled = mode == "stalled"

    @property
    def read_pins(self) -> list[str]:
        return [self.tachometer_pin] if self.tachometer_pin else []

    @property
    def write_pins(self) -> list[str]:
        return [self.pin]

    def set(self, key: str, value: int) -> None:
        self.speed()
        self.on = bool(value)

    def get(self, key: str) -> int:
        """The edges per second of the tachometer. The hook makes the edges, see gpio_level()."""
        edges = round(self.speed() * self.MAX_RPM * self.EDGES_PER_TURN / 60)
        return edges if edges > 1 else 0

    def state(self) -> dict[str, int | bool | str]:
        return {"type": "fan", "on": self.on, "rpm": round(self.speed() * self.MAX_RPM)}
