import os

from printer_hardware.axis import Axis
from printer_hardware.control import Control
from printer_hardware.fan import Fan
from printer_hardware.filament_sensor import FilamentSensor
from printer_hardware.heatbed import Heatbed
from printer_hardware.heater import Heater
from printer_hardware.output_pin import OutputPin
from printer_hardware.pin_handler import PinHandler
from printer_hardware.process_faults import KlipperFault, McuFault, MoonrakerFault
from printer_hardware.server import FakeHardwareServer
from printer_hardware.single_extruder import Extruder
from printer_hardware.state_io import STATE_FILE_PATH

SEED = os.environ.get("VKP_SEED") or "1"  # of the sensor noise

axis = [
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
    ),
]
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
    for letter, component in zip("xyz", axis, strict=True):
        control.add(f"endstop_{letter}", component.set_endstop_fault, ("triggered", "open"))
    for fan in (part_fan, heater_fan):
        control.add(fan.name, fan.set_fault, ("stalled",))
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
        hardware_components=axis + [heatbed, extruder] + io_pins,
        state_file_path=STATE_FILE_PATH,
    )
    fake_server.run()
