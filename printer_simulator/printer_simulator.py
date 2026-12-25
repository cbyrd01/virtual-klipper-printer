import os
from collections.abc import Sequence

from printer_hardware.axis import Axis
from printer_hardware.bed import Bed
from printer_hardware.control import Control
from printer_hardware.corexy import CoreXY, GantryAxis
from printer_hardware.fan import Fan
from printer_hardware.filament_sensor import FilamentSensor
from printer_hardware.heatbed import Heatbed
from printer_hardware.heater import Heater
from printer_hardware.output_pin import OutputPin
from printer_hardware.pin_handler import PinHandler
from printer_hardware.probe import Probe
from printer_hardware.process_faults import KlipperFault, McuFault, MoonrakerFault
from printer_hardware.server import FakeHardwareServer
from printer_hardware.single_extruder import Extruder
from printer_hardware.state_io import STATE_FILE_PATH
from printer_hardware.tmc_driver import TmcDriver

SEED = os.environ.get("VKP_SEED") or "1"  # of the noise of the sensors and the probe
PROFILE = os.environ.get("PRINTER_PROFILE") or "cartesian"

axes: Sequence[Axis | GantryAxis]
drivers: list[TmcDriver] = []
if PROFILE == "corexy":
    corexy = CoreXY()
    axes = corexy.axes
    motors: list[PinHandler] = [corexy.a, corexy.b, *corexy.z]
    position, height = corexy.position, corexy.height
    # In the order of the sections in corexy_drivers.cfg
    for number, (name, motor) in enumerate(
        zip(("x", "y", "z", "z1", "z2", "z3"), (corexy.a, corexy.b, *corexy.z), strict=True)
    ):
        drivers.append(TmcDriver(f"driver_{name}", number, motor))
    drivers.append(TmcDriver("driver_extruder", 6))
else:
    cartesian = [
        Axis(
            name="axis-x",
            position=150,
            min_pos=-15,
            max_pos=300,
            step_pin="chip1_gpio0",
            dir_pin="chip1_gpio1",
            enable_pin="chip1_gpio2",
            endstop_pin="chip1_gpio3",
            endstop_pos=0,
        ),
        Axis(
            name="axis-y",
            position=150,
            min_pos=-15,
            max_pos=300,
            step_pin="chip2_gpio0",
            dir_pin="chip2_gpio1",
            enable_pin="chip2_gpio2",
            endstop_pin="chip2_gpio3",
            endstop_pos=0,
        ),
        Axis(
            name="axis-z",
            position=30,
            min_pos=-2,
            max_pos=250,
            step_pin="chip3_gpio0",
            dir_pin="chip3_gpio1",
            enable_pin="chip3_gpio2",
            endstop_pin="chip3_gpio3",
            endstop_pos=0,
            distance_mm_per_rotation=8,
        ),
    ]
    axes, motors = cartesian, []

    def position() -> tuple[float, float]:
        return cartesian[0].position, cartesian[1].position

    def height(x: float, y: float) -> float:
        return cartesian[2].position


probe = Probe("probe", "chip3_gpio4", position, height, Bed(), SEED)
heatbed = Heatbed(name="heatbed", heater_pin="chip0_gpio0", sensor_pin="analog0", seed=SEED)
part_fan = Fan(name="fan", pin="chip6_gpio0", tachometer_pin="chip6_gpio5")
heater_fan = Fan(name="heater_fan", pin="chip6_gpio1", tachometer_pin="chip6_gpio6")
extruder = Extruder(
    name="extruder",
    step_pin="chip4_gpio0",
    dir_pin="chip4_gpio1",
    enable_pin="chip4_gpio2",
    heater_pin="chip4_gpio3",
    sensor_pin="analog1",
    part_fan=part_fan,
    seed=SEED,
)
filament_sensor = FilamentSensor(name="filament_sensor", pin="chip6_gpio3", extruder=extruder)
io_pins: list[PinHandler] = [
    filament_sensor,
    part_fan,
    heater_fan,
    Fan(name="controller_fan", pin="chip6_gpio2"),
    OutputPin(name="output_pin", pin="chip6_gpio4"),
]


def make_control() -> Control:
    control = Control()
    for name, heater in (("extruder", extruder.heater), ("heater_bed", heatbed.heater)):
        control.add(f"{name}_sensor", heater.set_sensor_fault, Heater.SENSOR_FAULTS)
        control.add(f"{name}_heater", heater.set_heater_fault, Heater.HEATER_FAULTS)
    for letter, axis in zip("xyz", axes, strict=True):
        if axis.read_pins:
            control.add(f"endstop_{letter}", axis.set_endstop_fault, ("triggered", "open"))
    control.add("probe", probe.set_fault, ("triggered", "open"))
    for fan in (part_fan, heater_fan):
        control.add(fan.name, fan.set_fault, ("stalled",))
    for driver in drivers:
        control.add(driver.name, driver.set_fault, driver.FAULTS)
    control.add("filament", filament_sensor.set_fault, ("runout",))
    for name, fault in (
        ("mcu", McuFault()),
        ("klipper", KlipperFault()),
        ("moonraker", MoonrakerFault()),
    ):
        control.add(name, fault.set_fault, fault.MODES)
    return control


if __name__ == "__main__":
    make_control().start()
    fake_server = FakeHardwareServer(
        hardware_components=[*axes, *motors, *drivers, probe, heatbed, extruder, *io_pins],
        state_file_path=STATE_FILE_PATH,
    )
    fake_server.run()
