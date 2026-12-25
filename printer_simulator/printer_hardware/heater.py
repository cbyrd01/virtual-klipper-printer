from .thermals import SensorNoise, ThermalMass, calc_adc_value

ADC_MAX = 4095


class Heater:
    """A heater with its temperature sensor, and the faults both can have."""

    SENSOR_FAULTS = {"open": ADC_MAX, "short": 0}  # what the ADC reads
    HEATER_FAULTS = {"dead": False, "stuck_on": True}  # what the heater does

    def __init__(self, thermal_mass: ThermalMass, noise: SensorNoise):
        self.thermal_mass = thermal_mass
        self.noise = noise
        self.pin_on = False
        self.sensor_fault: str | None = None
        self.heater_fault: str | None = None

    def set_pin(self, on: bool) -> None:
        self.pin_on = on
        self._apply()

    def _apply(self) -> None:
        on = self.HEATER_FAULTS[self.heater_fault] if self.heater_fault else self.pin_on
        self.thermal_mass.set_heater(on)

    def adc_value(self) -> int:
        if self.sensor_fault:
            return self.SENSOR_FAULTS[self.sensor_fault]
        return calc_adc_value(self.thermal_mass.get() + self.noise.get())

    def set_sensor_fault(self, mode: str | None) -> None:
        self.sensor_fault = mode

    def set_heater_fault(self, mode: str | None) -> None:
        self.heater_fault = mode
        self._apply()
