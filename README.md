[![License](https://img.shields.io/github/license/mainsail-crew/virtual-klipper-printer.svg)](https://github.com/mainsail-crew/virtual-klipper-printer/blob/master/LICENSE 'License')

---
# Virtual-Klipper-Printer

This project provides a Docker container that simulates a Klipper 3D printer,
allowing you to test and develop Klipper Components without needing a physical
printer. It also includes Moonraker, a dummy webcam, and a pre-configured
Klipper instance.

---

## Setup Instructions
There are two ways to set up the Virtual-Klipper-Printer. You can use the
pre-built Docker image from GitHub Container Registry or build the image
yourself using the provided Dockerfile.

### Prerequisites
* Docker and Docker Compose installed on your system (see
  [Docker Installation Guide](https://docs.docker.com/get-docker/))
* A terminal or command line interface to run Docker commands

### Option 1: Using Pre-built Docker Image (Recommended)
The recommended way to set up the Virtual-Klipper-Printer is to use the
pre-built Docker image available on GitHub Container Registry. This method is
simpler and faster, as it does not require building the image yourself.

1. Clone this repository
2. Open a terminal in the cloned folder
3. Run `docker compose up -d` to build the docker image and start the container
   in detached mode

### Option 2: Building the Docker Image Yourself
This option allows you to build the Docker image from the provided Dockerfile.
This is useful if you want to customize the image or if you prefer to build it
yourself. It's possible to change the Klipper Repo URL with this method. 

1. Clone this repository
2. Copy `docker-compose.build.yml` to `docker-compose.override.yml`.
3. Edit the `docker-compose.override.yml` file to change the `KLIPPER_REPO_URL`
   variable to your desired Klipper repository URL (default is the official
   Klipper repository)
4. Open a terminal in the cloned folder
5. Run `docker compose up -d --build` to build the docker image and start the
   container in detached mode

Alternatively you can execute `docker compose -f docker-compose.build.yml -f
docker-compose.yml up -d --build`
---

## Choosing the MCU (MCU_TYPE)
The image contains two virtual MCUs. `MCU_TYPE` selects which one runs:

| MCU_TYPE | What runs | MCU config |
|---|---|---|
| `linux` (default) | Klipper Linux MCU, hardware simulated by `printer_simulator`, rendered webcam image | `mcu_linux.cfg` |
| `avr` | Klipper AVR firmware (atmega644p) in simulavr, static webcam image | `mcu_avr.cfg` |

Set it in `docker-compose.yml`, in a `docker-compose.override.yml` or in an `.env`
file next to `docker-compose.yml`:

```
MCU_TYPE=avr
```

Then recreate the container with `docker compose up -d`.

The two MCUs use different pin names and serial ports. `mcu_<type>.cfg` holds
the `[mcu]` section and pin aliases (`[board_pins]`) for that MCU, and the addons
in `addons/` only use these aliases, so they work with both MCUs (see
[PINS.md](./PINS.md)). `printer.cfg` includes one of the MCU configs:

```
[include mcu_linux.cfg]
#[include mcu_avr.cfg]
```

On first start the example configs are copied into `printer_data/config` with the
include for the selected `MCU_TYPE` active. When you switch `MCU_TYPE` later,
switch this include in `printer.cfg` as well. The container log shows a warning
if `printer.cfg` does not include the config of the selected MCU. Configs from
older versions do not have these files yet; copy them from `~/example-configs/`
inside the container.

The AVR simulation is slow and tends to shut down with "Timer too close" during
longer moves on common CPUs (see #43); it is meant for special tests.

---

## Choosing the printer (PRINTER_PROFILE)
`PRINTER_PROFILE` selects what the simulator moves. Set it like `MCU_TYPE`. It needs the Linux MCU.

| PRINTER_PROFILE | Printer | Config |
|---|---|---|
| `cartesian` (default) | 300 x 300 x 250 mm, endstops at 0 | `basic_cartesian_kinematics.cfg` |
| `corexy` | 355 x 364 x 347 mm, similar to a Sovol SV08: X and Y home to the far end, Z homes with the probe, four Z motors level the gantry with `QUAD_GANTRY_LEVEL`, TMC2240 drivers move the motors, and an accelerometer measures resonances with `SHAPER_CALIBRATE` | `corexy_kinematics.cfg` |

Both have a probe and an uneven bed, so `BED_MESH_CALIBRATE`, `PROBE_ACCURACY` and
`PROBE_CALIBRATE` work. On first start `printer.cfg` includes the config of the selected profile.
To switch later, change the include too, or start with an empty config folder. The last line of
`corexy_kinematics.cfg` switches X and Y from endstop switches to sensorless homing. With `./vkp`:

```bash
PRINTER_PROFILE=corexy ./vkp reset
```

---

## Local tests and CI
`./vkp` builds the image from this checkout and runs one printer for automated tests. Its ports
are published on `127.0.0.1` only. The first start builds the image, which takes a few minutes.

| Command | What it does |
|---|---|
| `./vkp start` | Start, and wait until Klipper is ready |
| `./vkp stop` | Stop. Files, history and settings stay |
| `./vkp reset` | Delete the printer's data and start a new one (about 10 s) |
| `./vkp health` | Print the state. Exit code 0 when Klipper is ready |
| `./vkp logs [lines]` | Show the end of `klippy.log` |
| `./vkp build` | Rebuild the image |

Moonraker is then at `http://127.0.0.1:7125`. `VKP_PORT` and `VKP_WEBCAM_PORT` change the ports.

Klipper, Moonraker and the other sources are pinned to commits in the `Dockerfile`. To test
another Moonraker, name a tag or commit: `MOONRAKER_REF=v0.11.0 ./vkp build && ./vkp start`.
`scripts/update_pins.sh` moves the pins to the newest commits that are more than 3 days old. Run
`./vkp build`, `./vkp reset` and the tests after it.

The tests in `tests/` check the printer itself:

```bash
uv run --no-project --with pytest pytest tests -m "not slow"
uv run --no-project --with pytest pytest tests/test_corexy.py tests/test_probe.py tests/test_drivers.py tests/test_resonance.py  # with PRINTER_PROFILE=corexy
```

A test suite for a Moonraker client needs three steps, on a computer and in a CI job:

```bash
./vkp reset
MOONRAKER_URL=http://127.0.0.1:7125 pytest path/to/live/tests
./vkp stop
```

### Optional extras (VKP_EXTRAS)
`VKP_EXTRAS` switches on parts of Moonraker that need more than a printer. Name one or more:

| Extra | What it adds |
|---|---|
| `spoolman` | A real Spoolman at `http://127.0.0.1:7912` (`VKP_SPOOLMAN_PORT`). It starts without spools and makes no requests to the internet |
| `mqtt` | A real Mosquitto broker at `127.0.0.1:1883` (`VKP_MQTT_PORT`), no password. Moonraker publishes Klipper's status below `virtual-printer/` and takes API requests |
| `notifier` | Sends the events of a print to the topic `notifications` of the same broker |
| `timelapse` | `TIMELAPSE_TAKE_FRAME` in a print takes a picture, and a video is made at the end |

```bash
VKP_EXTRAS=spoolman,mqtt,notifier,timelapse ./vkp reset
docker compose -p vkp exec mqtt mosquitto_sub -v -t notifications   # watch the notifications
```

Like the profile, the extras are written into the config when the printer is new. After that, set the
same `VKP_EXTRAS` for `./vkp start`, and change the includes in `moonraker.conf` to switch one on or off.
`./vkp reset` also deletes Spoolman's data. `tests/test_extras.py` tests the extras that are on.

### Faults on demand
`./vkp fault` makes the simulated hardware or a program fail. Klipper and Moonraker have to notice
it themselves. It is an HTTP interface of its own on `127.0.0.1:7126` (`VKP_CONTROL_PORT`), so it
also works while Moonraker doesn't.

| Fault | Modes | What happens |
|---|---|---|
| `extruder_sensor`, `heater_bed_sensor` | `open`, `short` | Shutdown, "ADC out of range" |
| `extruder_heater`, `heater_bed_heater` | `dead` | Shutdown when heating, "not heating at expected rate" |
| | `stuck_on` | Heats without a target until "ADC out of range" |
| `endstop_x`, `endstop_y`, `endstop_z` | `open`, `triggered` | Homing fails with "No trigger", or ends at once |
| `fan`, `heater_fan` | `stalled` | The fan has power but reports 0 rpm |
| `probe` | `open`, `triggered` | "No trigger on probe", or "Probe triggered prior to movement" |
| `filament` | `runout` | The runout sensor pauses the print |
| `driver_x`, `driver_y`, `driver_z` to `driver_z3`, `driver_extruder` (CoreXY only) | `overheated`, `short`, `reset` | Shutdown, "TMC 'stepper_x' reports error" |
| | `silent` | Commands that write to the driver fail with "Unable to write tmc spi" |
| | `hot`, `open_load` | Only a warning in the status of the driver |
| `mcu` | `hang` | Shutdown, "Lost communication with MCU" |
| `klipper` | `shutdown`, `stopped` | Emergency stop, or no Klipper at all |
| `moonraker` | `slow`, `hang`, `stopped` | Answers take up to 2 s, never come, or connections fail |

```bash
./vkp fault                       # list
./vkp fault extruder_sensor/open  # the same as: curl -X POST http://127.0.0.1:7126/faults/extruder_sensor/open
./vkp fault end                   # end all faults
```

After a shutdown Klipper needs `FIRMWARE_RESTART`, as on a real printer. A restart of the
`klipper` service ends all faults of the hardware.

### What the simulated hardware does
Klipper and Moonraker are the real programs. These values of the hardware are made up:

* Heaters: 100 W for the nozzle and 500 W for the bed, room temperature 20 °C. The part fan and the
  extruded filament cool the nozzle.
* Temperature readings have noise with a standard deviation of 0.1 °C. It repeats with the same
  `VKP_SEED` (default 1), counted from the start of the simulator.
* The part fan and the hotend fan turn at up to 5000 rpm and need about 2 s to get there. Klipper
  measures the speed from a tachometer.
* The filament sensor moves with the extruder.
* The bed is tilted, bowed and twisted, about 0.25 mm in total (`bed.py`). The probe sits 20 mm to
  the right of the nozzle, 10 mm behind it and triggers 2 mm above the bed, with a standard
  deviation of 0.002 mm.
* The gantry of the CoreXY printer is up to 2.5 mm crooked when the simulator starts.
* Its TMC2240 drivers are on SPI (the real SV08 has TMC2209 on UART). They answer `DUMP_TMC`,
  `SET_TMC_CURRENT` and `SET_TMC_FIELD`, count the motor steps and report errors. Current,
  StealthChop and CoolStep are only registers: they don't change how the motor moves. A driver has
  45 °C, 130 °C with the fault `hot` and 165 °C with `overheated`, and measures 24 V.
* StallGuard only notices the end of an axis. `driver_SGT` works from -7 to 2 and `driver_SG4_THRS`
  from 21 to 100 (`tmc2240.c`). The values for a real printer are different.
* The toolhead has an ADXL345 accelerometer and one resonance per axis: 58 Hz for X and 42 Hz for
  Y, both with a damping ratio of 0.08 (`accelerometer.c`). The vibration is calculated from the
  motor steps, so an input shaper reduces it. It is the same at every position and speed, there is
  no second peak, and the belts don't differ. The noise is 40 mm/s² (standard deviation). Single
  motor steps add up to about 1000 mm/s², because motors have no inertia here.
* Motors have no inertia. They lose steps only at the end of an axis.

### Limits
* The host or VM runs the simulated MCU late now and then. Its clock then waits, at most 300 ms
  behind real time, and `/tmp/klipper_mcu*` in the container says once a minute how much. Longer
  delays, such as a computer that sleeps, shut Klipper down with "Rescheduled timer in the past".
  `FIRMWARE_RESTART` or `./vkp reset` brings it back.
* A print takes as long as on a real printer. It can't run faster than real time.

---

## Configure a Dummy-Webcam
To configure a dummy-webcam, use the following URLs:
   * Stream: `http://localhost:8110/?action=stream`
   * Snapshot: `http://localhost:8110/?action=snapshot`

---

## Common Docker commands
* Get all container IDs and status: `docker ps -a`
* Get only the ID of running containers: `docker ps`
* Access a containers shell: `docker exec -it printer bash`
* Start/Restart/Stop a container: `docker container start/restart/stop printer`
* Remove a container: `docker container rm printer`

## Using supervisorctl

1. Access the containers shell: `docker exec -it printer bash`
2. Use `supervisorctl status` to inspect service status
3. Start/restart/stop all services `supervisorctl start/restart/stop all`
4. Start/restart/stop a specific service `supervisorctl start/restart/stop <service_name>`

## Architecture

Inside the Docker container multiple services are started and controlled via supervisor.

- `klipper_klippy`: This is the main Klipper service that runs the Klipper firmware and handles communication with the printer.
- `klipper_mcu`: This service simulates the microcontroller unit (MCU).
- `printer_simulator`: This service simulates the printer hardware, providing fake responses to Klipper's commands.
- `moonraker`: This is the Moonraker service that provides a web API for Klipper and handles communication with the frontend.
- `webcamd`: This service simulates a webcam stream for Klipper.

The klipper_mcu is supposed to be running on a dedicated Microcontroller or SoC. The Klipper MCU code is compiled with Build-Target "Linux".  
Reading Sensor Outputs and controlling GPIO Pins etc. is done via Syscalls to specific paths/devices in the linux file tree.
For emulation of a working printer those Syscalls are intercepted (see `printer_simulator/hardware_bridge_hook.c`) and redirected to a Python-Service.  
The  Python-Service simulates a 3D Printer Hardware including thermals and the movement system.  
From the current system state an Image Stream is derived

```mermaid
graph TD 
  MAINSAIL[mainsail]
  MOONRAKER[moonraker]
  KLIPPY[klipper_klippy]
  MCU[klipper_mcu]
  SIM[printer_simulator]
  STATE[(printer_state.json)]
  RENDER[printer_renderer]
  IMG[(image0.jpg)]
  CAM[webcamd]
  MAINSAIL --http://localhost:7125--> MOONRAKER 
  MAINSAIL --http://localhost:8110--> CAM
  MOONRAKER --unix://~/printer_data/comms/klippy.sock--> KLIPPY
  KLIPPY --unix:///tmp/klipper_host_mcu--> MCU
  MCU --via hardware_bridge_hook.so unix:///tmp/printer_hook.sock--> SIM
  SIM --file write--> STATE
  STATE --file read--> RENDER
  RENDER --render image--> IMG
  CAM --read image--> IMG

```

## Performance considerations

It is expected that the klipper_mcu service is running on dedicated hardware to ensure realtime accuracy of the printer hardware.
Communication between klipper_mcu and the printer_simulator leads to latency which can trip timing safeguards in klipper.
The printer_simulator needs to execute as fast as possible to avoid this.

## Code Quality (printer_simulator)

The `printer_simulator` subproject includes:

- `ruff` for linting and formatting
- `mypy` for static type checks
- `pre-commit` for local git hooks

### Setup

```bash
cd printer_simulator
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
cd ..
pre-commit install
```

### Manual checks

```bash
cd printer_simulator
source .venv/bin/activate
make lint
make format
make typecheck
```
