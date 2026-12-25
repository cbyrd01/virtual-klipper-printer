"""A CoreXY printer whose gantry hangs on four Z motors, similar to a Sovol SV08 or a Voron 2.4."""

from collections.abc import Callable

from .pin_handler import PinHandler


class Motor(PinHandler):
    """A stepper motor. Where the frame is in the way (blocked), it loses the step."""

    def __init__(
        self,
        name: str,
        chip: int,
        position: float,
        mm_per_step: float,
        blocked: Callable[[], bool],
    ):
        self.name = name
        self.step_pin, self.dir_pin, self.enable_pin = (f"chip{chip}_gpio{i}" for i in range(3))
        self.position = position
        self.mm_per_step = mm_per_step
        self.blocked = blocked
        self.direction = 0
        self.enabled = True
        self.stalled = False

    def get_name(self) -> str:
        return self.name

    @property
    def read_pins(self) -> list[str]:
        return []

    @property
    def write_pins(self) -> list[str]:
        return [self.step_pin, self.dir_pin, self.enable_pin]

    def set(self, key: str, value: int) -> None:
        if key == self.step_pin:
            if self.enabled and value:
                before = self.position
                self.position += self.mm_per_step if self.direction else -self.mm_per_step
                self.stalled = self.blocked()
                if self.stalled:
                    self.position = before
        elif key == self.dir_pin:
            self.direction = value
        else:
            self.enabled = bool(value)

    def get(self, key: str) -> int:
        print(f"[{self.name}] cannot read pin {key} - pin is write-only")
        return 0

    def state(self) -> dict[str, float | bool | str]:
        return {"type": "motor", "position": self.position, "enabled": self.enabled}


class GantryAxis(PinHandler):
    """An axis that no single motor moves, with an endstop at its end if it has a pin for one."""

    def __init__(
        self,
        name: str,
        max_pos: float,
        get_position: Callable[[], float],
        endstop_pin: str | None = None,
    ):
        self.name = name
        self.min_pos = 0.0
        self.max_pos = max_pos
        self.get_position = get_position
        self.endstop_pin = endstop_pin
        self.endstop_fault: str | None = None

    @property
    def position(self) -> float:
        return self.get_position()

    def set_endstop_fault(self, mode: str | None) -> None:
        self.endstop_fault = mode

    def get_name(self) -> str:
        return self.name

    @property
    def read_pins(self) -> list[str]:
        return [self.endstop_pin] if self.endstop_pin else []

    @property
    def write_pins(self) -> list[str]:
        return []

    def set(self, key: str, value: int) -> None:
        print(f"[{self.name}] cannot set pin {key} to {value} - pin is read-only")

    def get(self, key: str) -> int:
        if self.endstop_fault:
            return 1 if self.endstop_fault == "triggered" else 0
        return 1 if self.position >= self.max_pos else 0

    def state(self) -> dict[str, float | str]:
        return {
            "type": "gantry_axis",
            "position": self.position,
            "min_pos": self.min_pos,
            "max_pos": self.max_pos,
        }


class CoreXY:
    SIZE = (355.0, 364.0, 347.0)
    PLAY = 3.0  # mm between the end of an axis and the frame
    # Where the Z belts hold the gantry: gantry_corners of [quad_gantry_level]
    BELTS = ((-60.0, -10.0), (410.0, 420.0))
    RACKED = (0.0, 1.5, -1.0, 0.8)  # how crooked the gantry is at the start, in mm

    def __init__(self) -> None:
        xy_step, z_step = 40 / 3200, 40 / (80 / 12) / 3200
        # The nozzle starts at 150, 150, 30
        self.a = Motor("motor-a", 1, 300.0, xy_step, self._hits_frame)
        self.b = Motor("motor-b", 2, 0.0, xy_step, self._hits_frame)
        # front left, back left, back right, front right
        self.z = [
            Motor(f"motor-z{i}", chip, 30 + offset, z_step, self._at_z_end)
            for i, (chip, offset) in enumerate(zip((3, 7, 8, 9), self.RACKED, strict=True))
        ]
        self.axes = [
            GantryAxis("axis-x", self.SIZE[0], lambda: self.position()[0], "chip1_gpio3"),
            GantryAxis("axis-y", self.SIZE[1], lambda: self.position()[1], "chip2_gpio3"),
            GantryAxis("axis-z", self.SIZE[2], lambda: self.height(*self.position())),
        ]

    def position(self) -> tuple[float, float]:
        a, b = self.a.position, self.b.position
        return (a + b) / 2, (a - b) / 2

    def _hits_frame(self) -> bool:
        return any(
            not -self.PLAY <= position <= size + self.PLAY
            for position, size in zip(self.position(), self.SIZE, strict=False)
        )

    def _at_z_end(self) -> bool:
        return any(not -5 <= motor.position <= self.SIZE[2] + 5 for motor in self.z)

    def height(self, x: float, y: float) -> float:
        """The height of the gantry at a place. It twists like the bed of QUAD_GANTRY_LEVEL."""
        (left, front), (right, back) = self.BELTS
        u, v = (x - left) / (right - left), (y - front) / (back - front)
        front_left, back_left, back_right, front_right = (motor.position for motor in self.z)
        return (1 - v) * ((1 - u) * front_left + u * front_right) + v * (
            (1 - u) * back_left + u * back_right
        )
