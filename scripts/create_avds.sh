#!/usr/bin/env bash
set -euo pipefail
AVD_HOME="$HOME/.android/avd"
IMG_DIR="system-images/android-35/google_apis/arm64-v8a/"
mkdir -p "$AVD_HOME"

make_avd() {
  local name="$1" w="$2" h="$3" density="$4"
  local d="$AVD_HOME/$name.avd"
  rm -rf "$d" "$AVD_HOME/$name.ini"
  mkdir -p "$d"
  cat > "$AVD_HOME/$name.ini" <<EOF
avd.ini.encoding=UTF-8
path=$d
path.rel=avd/$name.avd
target=android-35
EOF
  cat > "$d/config.ini" <<EOF
AvdId=$name
PlayStoreEnabled=false
abi.type=arm64-v8a
hw.cpu.arch=arm64
hw.cpu.ncore=4
image.sysdir.1=$IMG_DIR
tag.id=google_apis
tag.display=Google APIs
hw.ramSize=8192
skin.dynamic=yes
skin.name=${w}x${h}
hw.lcd.density=$density
hw.lcd.width=$w
hw.lcd.height=$h
hw.mainKeys=no
hw.keyboard=yes
hw.accelerometer=yes
hw.gps=yes
hw.gpu.enabled=yes
hw.gpu.mode=auto
hw.battery=yes
hw.sensors.orientation.yes=1
disk.dataPartition.size=6G
EOF
  echo "created $name (${w}x${h} @ ${density}dpi)"
}

# Phone (biometric test target — fingerprint enrolled at runtime via adb emu fingerpress)
make_avd horizon_phone_api35 1080 2400 420
# Tablet (split-pane test target)
make_avd horizon_tablet_api35 1600 2560 320
# PIN-only phone (R-027 fallback — NO fingerprint enrollment on this AVD)
make_avd horizon_pin_only_35 1080 2400 420

export ANDROID_HOME="$HOME/Library/Android/sdk"
"$ANDROID_HOME/emulator/emulator" -list-avds