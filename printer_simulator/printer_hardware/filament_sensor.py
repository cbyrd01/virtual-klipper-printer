from .pin_handler import PinHandler
from .single_extruder import Extruder


class FilamentSensor(PinHandler):
    """
    Simulates a filament motion sensor. Its pin changes for each MM_PER_PULSE of filament that
    the extruder moves, until the filament has run out.
    """

    MM_PER_PULSE = 1.0

    def __init__(self, name: str, pin: str, extruder: Extruder):
        self.name = name
        self.pin = pin
        self.extruder = extruder
        self.ran_out_at: float | None = None

    def get_name(self) -> str:
        return self.name

    def set_fault(self, mode: str | None) -> None:
        self.ran_out_at = self.extruder.filament_mm if mode else None

    @property
    def read_pins(self) -> list[str]:
        return [self.pin]

    @property
    def write_pins(self) -> list[str]:
        return []

    def set(self, key: str, value: int) -> None:
        print(f"[{self.name}] cannot set pin {key} to {value} - pin is read-only")

    def get(self, key: str) -> int:
        moved = self.extruder.filament_mm if self.ran_out_at is None else self.ran_out_at
        return int(moved / self.MM_PER_PULSE) % 2

    def state(self) -> dict[str, int | bool | str]:
        return {
            "type": "filament_sensor",
            "value": self.get(self.pin),
            "filament_present": self.ran_out_at is None,
        }
