#!/usr/bin/env bash
set -euo pipefail

project=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export ARDUINO_DIRECTORIES_DATA="$work/data"
export ARDUINO_DIRECTORIES_DOWNLOADS="$work/downloads"
export ARDUINO_DIRECTORIES_USER="$work/user"
name=RGBMerge_OpenRGB_Hybrid_v2
sketch="$work/$name"
output=${1:-"$project/build/firmware"}
mkdir -p "$sketch" "$output"
output=$(cd "$output" && pwd)
cp "$project/$name.ino" "$project/ChristmasRender.h" "$project/ChristmasTables.h" "$sketch/"

arduino-cli version
arduino-cli core update-index
arduino-cli core install arduino:avr@1.8.3
arduino-cli lib install FastLED@3.5.0
arduino-cli compile --fqbn arduino:avr:uno --output-dir "$output" "$sketch"
sha256sum "$output/$name.ino.hex"
