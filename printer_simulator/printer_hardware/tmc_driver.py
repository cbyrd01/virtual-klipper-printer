from .corexy import Motor
from .pin_handler import PinHandler


class TmcDriver(PinHandler):
    """
    The errors of a TMC2240 stepper driver. Its registers are in tmc2240.c, which reads the state
    from here: bits 0 to 2 as in tmc2240.h, the others are the error bits of DRV_STATUS.
    """

    FAULTS = {
        "overheated": 1 << 25 | 1 << 26,
        "short": 1 << 27,
        "reset": 1 << 0,
        "silent": 1 << 1,
        "hot": 1 << 26,
        "open_load": 1 << 29 | 1 << 30,
    }
    STALLED = 1 << 2

    def __init__(self, name: str, number: int, motor: Motor | None = None):
        self.name = name
        self.key = f"tmc{number}"
        self.motor = motor
        self.fault: str | None = None

    def set_fault(self, mode: str | None) -> None:
        self.fault = mode

    def get_name(self) -> str:
        return self.name

    @property
    def read_pins(self) -> list[str]:
        return [self.key]

    @property
    def write_pins(self) -> list[str]:
        return []

    def set(self, key: str, value: int) -> None:
        print(f"[{self.name}] cannot set {key} to {value} - it is read-only")

    def get(self, key: str) -> int:
        errors = self.FAULTS[self.fault] if self.fault else 0
        return errors | (self.STALLED if self.motor and self.motor.stalled else 0)

    def state(self) -> dict[str, str | None]:
        return {"type": "tmc_driver", "fault": self.fault}
