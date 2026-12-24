#!/usr/bin/env bash
# Moves the pinned sources in the Dockerfile to the newest commits that are more than 3 days old.
# The base image and simulavr (no commits since 2020) are changed by hand.
set -euo pipefail
cd "$(dirname "$0")/.."

before="$(python3 -c 'from datetime import *; print((datetime.now(timezone.utc) - timedelta(days=3)).date())')"

pin() { # <ARG name> <GitHub repository>
  local url="https://api.github.com/repos/$2/commits?per_page=1&until=${before}T00:00:00Z"
  local sha
  sha="$(curl -fsS "$url" | python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["sha"])')"
  set_arg "$1" "$sha"
}

set_arg() {
  python3 - "$1" "$2" <<'EOF'
import re, sys
name, value = sys.argv[1:]
text = open("Dockerfile").read()
text, count = re.subn(rf"(?m)^ARG {name}=.*$", f"ARG {name}={value}", text)
assert count == 1, f"{name}: found {count} times"
open("Dockerfile", "w").write(text)
EOF
  echo "$1=$2"
}

pin KLIPPER_REF Klipper3d/klipper
pin MOONRAKER_REF Arksine/moonraker
pin TIMELAPSE_REF mainsail-crew/moonraker-timelapse
pin MJPG_STREAMER_REF jacksonliam/mjpg-streamer
set_arg PYTHON_PACKAGES_BEFORE "$before"
