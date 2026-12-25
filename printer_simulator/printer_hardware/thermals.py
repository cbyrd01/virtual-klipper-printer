import random
import time
from collections.abc import Callable


def calc_adc_value(temperature_c: float) -> int:
    """
    Converts a temperature in Celsius to a corresponding ADC value for a 12-bit ADC (0-4095) and a 3.3V reference.
    According to this sample config for a heater

    [adc_temperature heater_bed_adc]
    temperature1: 0
    voltage1: 0
    temperature2: 500
    voltage2: 3.3

    [heater_bed]
    heater_pin: ...
    sensor_pin: ...
    sensor_type: heater_bed_adc
    adc_voltage: 3.3
    """
    adc_max = 4095
    voltage = (temperature_c / 500) * 3.3
    adc_value = round((voltage / 3.3) * adc_max)
    return max(0, min(adc_max, adc_value))


class SensorNoise:
    """
    Noise of a temperature sensor in degrees. It only depends on the seed, the name and the time
    since the start, so the same seed gives the same noise again.
    """

    STANDARD_DEVIATION = 0.1
    INTERVAL = 0.05  # seconds, as often as the server looks for new values

    def __init__(self, seed: str, name: str):
        self._random = random.Random(f"{seed} {name}")
        self._start = time.monotonic()
        self._samples = 0
        self._value = 0.0

    def get(self) -> float:
        due = int((time.monotonic() - self._start) / self.INTERVAL)
        while self._samples < due:
            self._value = self._random.gauss(0, self.STANDARD_DEVIATION)
            self._samples += 1
        return self._value


class ThermalMass:
    """
    Simplified model of a thermal mass for simulating heatbed and extruder temperatures.
    Simulates a water-based thermal mass.

    Heat input:    dT = (P * dt) / (m * c)
    Cooling:       Newton's law of cooling, k is higher in the air flow of a fan
                    dT = -k * (T - T_ambient) * dt
    Extrusion:     the filament takes the heat that it needs to reach the temperature
    """

    SPECIFIC_HEAT_WATER = 4182  # J / (kg * K)
    # 1.75 mm PLA: 2.405 mm2 * 1.24 mg/mm3 * 1.8 J/(g*K)
    FILAMENT_HEAT_PER_MM = 0.0054  # J / (mm * K)

    def __init__(
        self,
        mass_kg: float,
        heating_power_watts: float,
        ambient_temp: float = 20.0,
        cooling_coefficient: float = 0.01,  # k, higher = faster cooling
        initial_temp: float = 20.0,
        air_flow: Callable[[], float] = lambda: 0.0,  # of a fan, 0 to 1
        air_flow_cooling: float = 0.003,  # added to k at full air flow
    ):
        self._mass_kg = mass_kg
        self._ambient_temp = ambient_temp
        self._cooling_coefficient = cooling_coefficient
        self._temperature = initial_temp
        self._heating_power_watts = heating_power_watts
        self._air_flow = air_flow
        self._air_flow_cooling = air_flow_cooling
        self._is_active = False
        self._time = time.monotonic()

    def __update_temperature(self) -> None:
        current_time = time.monotonic()
        dt = current_time - self._time
        self._time = current_time
        heat_capacity = self._mass_kg * self.SPECIFIC_HEAT_WATER

        # Heat input from heater
        if self._is_active:
            self._temperature += (self._heating_power_watts * dt) / heat_capacity

        # Cooling according to Newton's law of cooling
        k = self._cooling_coefficient + self._air_flow_cooling * self._air_flow()
        self._temperature -= k * (self._temperature - self._ambient_temp) * dt

    def set_heater(self, on: bool) -> None:
        self.__update_temperature()
        self._is_active = on

    def extrude(self, mm: float) -> None:
        heat = self.FILAMENT_HEAT_PER_MM * mm * (self._temperature - self._ambient_temp)
        self._temperature -= heat / (self._mass_kg * self.SPECIFIC_HEAT_WATER)

    def get(self) -> float:
        self.__update_temperature()
        return self._temperature
