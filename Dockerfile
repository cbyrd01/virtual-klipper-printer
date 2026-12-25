# Debian 13 with Python 3.13, the newest Python that Klipper's pinned msgspec has wheels for
ARG BASE_IMAGE=python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

FROM ${BASE_IMAGE} AS builder

RUN apt-get update && apt-get install -y \
    --no-install-recommends \
    --no-install-suggests \
    ### non-specific packages \
    git swig \
    ### klipper \
    build-essential cmake libcurl4-openssl-dev \
    libssl-dev libffi-dev libjpeg-dev \
    g++ make \
    ### klipper avr firmware and simulavr (MCU_TYPE=avr) \
    avr-libc binutils-avr gcc-avr rst2pdf help2man texinfo \
    ### \
    && pip install --no-cache-dir setuptools==78.1.1 uv==0.14.0 \
    ### clean up \
    && apt-get -y autoremove \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/* 

WORKDIR /home/printer

# Python packages without an exact version resolve to the newest release before this date
ARG PYTHON_PACKAGES_BEFORE=2026-12-21
ENV UV_EXCLUDE_NEWER=${PYTHON_PACKAGES_BEFORE} UV_PYTHON=/usr/local/bin/python3 UV_LINK_MODE=copy

### Prepare our applications
#### Klipper
# Sources are pinned to a commit so that a rebuild gives the same printer. The clones keep the
# history without file contents: Klipper and Moonraker derive their version from the git tags.
ARG KLIPPER_REPO=https://github.com/Klipper3d/klipper.git
ARG KLIPPER_REF=9ef7a5b018ce7e5c35ea1a5f25ffe332d9bf9247
RUN git clone --filter=blob:none --no-checkout ${KLIPPER_REPO} /home/printer/klipper \
    && git -C /home/printer/klipper checkout -q -B master ${KLIPPER_REF} \
    && uv venv -q /home/printer/klippy-env \
    && uv pip install --no-cache -p /home/printer/klippy-env -r /home/printer/klipper/scripts/klippy-requirements.txt \
        numpy  # for SHAPER_CALIBRATE

#### Build Firmware
# Two firmwares, selected at runtime with MCU_TYPE: the Linux MCU (default) and the AVR
# firmware for simulavr. olddefconfig fills in options newer Klipper versions added.

## Linux MCU
COPY config/linux.config /home/printer/klipper/.config
RUN cd /home/printer/klipper \
    && make olddefconfig \
    && make \
    && mkdir -p /home/printer/klipper_out \
    && cp out/klipper.elf /home/printer/klipper_out \
    && cp out/klipper.dict /home/printer/klipper_out \
    && rm -f .config \
    && make clean

## AVR MCU for simulavr
COPY config/simulavr.config /home/printer/klipper/.config
RUN cd /home/printer/klipper \
    && make olddefconfig \
    && make \
    && cp out/klipper.elf /home/printer/klipper_out/klipper_avr.elf \
    && cp out/klipper.dict /home/printer/klipper_out/klipper_avr.dict \
    && rm -f .config \
    && make clean

#### Simulavr (MCU_TYPE=avr)
ARG SIMULAVR_REF=32985f745c237bf8dcd2718235d01c8b1fb0491d
RUN git clone https://git.savannah.nongnu.org/git/simulavr.git /home/printer/simulavr \
    && cd /home/printer/simulavr \
    && git checkout -q -B master ${SIMULAVR_REF} \
    && make python \
    && make build

#### Moonraker
ARG MOONRAKER_REPO=https://github.com/Arksine/moonraker.git
ARG MOONRAKER_REF=a07e982a14f77f0bedc15d991df6494abdcf191d
RUN git clone --filter=blob:none --no-checkout ${MOONRAKER_REPO} /home/printer/moonraker \
    && git -C /home/printer/moonraker checkout -q -B master ${MOONRAKER_REF} \
    && uv venv -q /home/printer/moonraker-env \
    && cd /home/printer/moonraker/scripts \
    && uv pip install --no-cache -p /home/printer/moonraker-env -r moonraker-requirements.txt

#### Moonraker Timelapse
ARG TIMELAPSE_REF=c7fff11e542b95e0e15b8bb1443cea8159ac0274
RUN git clone https://github.com/mainsail-crew/moonraker-timelapse \
    && git -C moonraker-timelapse checkout -q -B main ${TIMELAPSE_REF}

#### MJPG-Streamer
ARG MJPG_STREAMER_REF=310b29f4a94c46652b20c4b7b6e5cf24e532af39
RUN git clone https://github.com/jacksonliam/mjpg-streamer \
    && cd mjpg-streamer \
    && git checkout -q -B master ${MJPG_STREAMER_REF} \
    && cd mjpg-streamer-experimental \
    && mkdir _build \
    && cd _build \
    && cmake -DPLUGIN_INPUT_HTTP=OFF -DPLUGIN_INPUT_UVC=OFF -DPLUGIN_OUTPUT_FILE=OFF -DPLUGIN_OUTPUT_RTSP=OFF -DPLUGIN_OUTPUT_UDP=OFF .. \
    && cd .. \
    && make \
    && rm -rf _build

# split of package installation and code for better caching
COPY printer_simulator/requirements.txt /home/printer/printer_simulator/requirements.txt
RUN uv venv -q /home/printer/simulator-env \
    && uv pip install --no-cache -p /home/printer/simulator-env -r /home/printer/printer_simulator/requirements.txt
COPY printer_simulator /home/printer/printer_simulator
RUN cd /home/printer/printer_simulator && make

## --------- This is the runner image

FROM ${BASE_IMAGE} AS runner
# More Debian packages, for example ffmpeg (434 MB), which moonraker-timelapse needs for videos
ARG EXTRA_PACKAGES=
RUN apt-get update && apt-get install -y \
    --no-install-recommends \
    --no-install-suggests \
    ### non-specific packages \
    git \
    supervisor \
    sudo \
    ### moonraker \
    libopenjp2-7 \
    libsodium-dev \
    zlib1g-dev \
    libjpeg-dev \
    curl \
    iproute2 \
    ### moonraker-timelapse \
    wget \
    ${EXTRA_PACKAGES} \
    ### klipper c_helper.so dependencies \
    gcc \
    ### clean up \
    && apt-get -y autoremove \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/* 

RUN groupadd --force -g 1000 printer \
    && useradd -rm -d /home/printer -g 1000 -u 1000 printer \
    && usermod -aG dialout,tty,sudo printer \
    && echo 'printer ALL=(ALL:ALL) NOPASSWD:ALL' >> /etc/sudoers.d/printer

### copy all required files
COPY config/supervisord.conf /etc/supervisor/supervisord.conf
COPY config/supervisor-mcu-linux.conf config/supervisor-mcu-avr.conf /etc/supervisor/
COPY scripts/start.sh /bin/start
COPY scripts/service_control.sh /bin/service_control
COPY scripts/start_mcu.sh /bin/start_mcu

### make entrypoint executable
RUN chmod +x /bin/start
RUN chmod +x /bin/service_control
RUN chmod +x /bin/start_mcu

USER printer
WORKDIR /home/printer

# Copy our prebuilt applications from the builder stage
COPY --from=builder --chown=printer:printer /home/printer/klippy-env ./klippy-env
COPY --from=builder --chown=printer:printer /home/printer/moonraker-env ./moonraker-env
COPY --from=builder --chown=printer:printer /home/printer/simulator-env ./simulator-env
COPY --from=builder --chown=printer:printer /home/printer/klipper/ ./klipper/
COPY --from=builder --chown=printer:printer /home/printer/moonraker ./moonraker
COPY --from=builder --chown=printer:printer /home/printer/moonraker-timelapse ./moonraker-timelapse
COPY --from=builder --chown=printer:printer /home/printer/klipper_out/ ./klipper/out/
COPY --from=builder --chown=printer:printer /home/printer/simulavr ./simulavr
COPY --from=builder --chown=printer:printer /home/printer/mjpg-streamer/mjpg-streamer-experimental ./mjpg-streamer
COPY --from=builder --chown=printer:printer /home/printer/printer_simulator/ ./printer_simulator/

# Copy example configs and dummy streamer images
COPY --chown=printer:printer ./example-configs/ ./example-configs/
# copy one image as placeholder
COPY --chown=printer:printer ./mjpg_streamer_images/image0.jpg ./mjpg_streamer_images/image0.jpg

# Healthy means that Moonraker answers and Klipper is ready
HEALTHCHECK --interval=10s --timeout=5s --start-period=60s --start-interval=1s --retries=3 \
    CMD curl -fsS http://127.0.0.1:7125/printer/info | grep -q '"state": *"ready"'

USER printer
ENTRYPOINT ["/bin/start"]
