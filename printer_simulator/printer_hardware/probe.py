import random
from collections.abc import Callable

from .bed import Bed
from .pin_handler import PinHandler


class Probe(PinHandler):
    """
    Simulates a probe beside the nozzle. It triggers when the nozzle is Z_OFFSET above the bed at
    the place of the probe, a bit earlier or later each time.
    """

    X_OFFSET, Y_OFFSET, Z_OFFSET = 20.0, 10.0, 2.0  # as in [probe] of printer.cfg
    STANDARD_DEVIATION = 0.002  # mm

    def __init__(
        self,
        name: str,
        pin: str,
        position: Callable[[], tuple[float, float]],
        height: Callable[[float, float], float],
        bed: Bed,
        seed: str,
    ):
        self.name = name
        self.pin = pin
        self.position = position  # of the nozzle
        self.height = height  # of the gantry at a place
        self.bed = bed
        self.fault: str | None = None
        self._random = random.Random(f"{seed} {name}")
        self._error = 0.0
        self._used = False

    def get_name(self) -> str:
        return self.name

    def set_fault(self, mode: str | None) -> None:
        self.fault = mode

    @property
    def read_pins(self) -> list[str]:
        return [self.pin]

    @property
    def write_pins(self) -> list[str]:
        return []

    def set(self, key: str, value: int) -> None:
        print(f"[{self.name}] cannot set pin {key} to {value} - pin is read-only")

    def get(self, key: str) -> int:
        if self.fault:
            return 1 if self.fault == "triggered" else 0
        x, y = self.position()
        x, y = x + self.X_OFFSET, y + self.Y_OFFSET
        above = self.height(x, y) - self.bed.height(x, y) - self.Z_OFFSET
        if above <= self._error:
            self._used = True
            return 1
        if self._used and above > 0.1:  # lifted: the next touch differs a little
            self._error = self._random.gauss(0, self.STANDARD_DEVIATION)
            self._used = False
        return 0

    def state(self) -> dict[str, int | str]:
        return {"type": "probe", "triggered": self.get(self.pin)}
