#!/usr/bin/env bash
# Uses a test double of OHU. NEVER run against a handset or an emulator with real OHU installed.
set -euo pipefail
[[ $# == 2 && "$1" == emulator-* && "$2" == /* ]] || { echo 'Usage: run.sh emulator-SERIAL /absolute/companion.apk'; exit 2; }
serial=$1
apk=$2
cd "$(dirname "$0")/../.."
sdk=${ANDROID_HOME:-"$HOME/Library/Android/sdk"}
adb="$sdk/platform-tools/adb"
tools="$sdk/build-tools/36.1.0"
android_jar="$sdk/platforms/android-36.1/android.jar"
[[ $("$adb" -s "$serial" shell getprop ro.kernel.qemu | tr -d '\r') == 1 ]] || { echo 'Refusing a non-emulator device'; exit 2; }
if "$adb" -s "$serial" shell pm path com.andrerinas.headunitrevived | rg -q package:; then
    echo 'Use a disposable emulator without Open Headunit installed.'; exit 2
fi
scratch=$(mktemp -d)
old_displays=$("$adb" -s "$serial" shell settings get global overlay_display_devices | tr -d '\r')
old_services=$("$adb" -s "$serial" shell settings get secure enabled_accessibility_services | tr -d '\r')
old_accessibility=$("$adb" -s "$serial" shell settings get secure accessibility_enabled | tr -d '\r')
cleanup() {
    "$adb" -s "$serial" shell settings put global overlay_display_devices "$old_displays" >/dev/null
    "$adb" -s "$serial" shell settings put secure enabled_accessibility_services "$old_services" >/dev/null
    "$adb" -s "$serial" shell settings put secure accessibility_enabled "$old_accessibility" >/dev/null
    "$adb" -s "$serial" uninstall com.andrerinas.headunitrevived >/dev/null || true
    "$adb" -s "$serial" uninstall dev.hlauncher.mirror.test >/dev/null || true
    rm -rf "$scratch"
}
trap cleanup EXIT
compile() {
    local name=$1 manifest=$2
    shift 2
    mkdir -p "$scratch/$name/classes" "$scratch/$name/dex"
    "$tools/aapt2" link -I "$android_jar" --manifest "$manifest" -o "$scratch/$name/raw.apk"
    javac --release 8 -cp "$android_jar:$apk" -d "$scratch/$name/classes" "$@"
    jar cf "$scratch/$name/classes.jar" -C "$scratch/$name/classes" .
    "$tools/d8" --min-api 30 --lib "$android_jar" --output "$scratch/$name/dex" "$scratch/$name/classes.jar"
    (cd "$scratch/$name/dex" && zip -q "$scratch/$name/raw.apk" classes.dex)
    "$tools/zipalign" -f -p 4 "$scratch/$name/raw.apk" "$scratch/$name/aligned.apk"
    "$tools/apksigner" sign --ks "$HOME/.android/debug.keystore" --ks-pass pass:android --key-pass pass:android \
        --out "$scratch/$name.apk" "$scratch/$name/aligned.apk"
    "$adb" -s "$serial" install -r "$scratch/$name.apk"
}
"$adb" -s "$serial" install -r "$apk"
compile fixture tests/device/fixture.xml tests/device/AapProjectionActivity.java tests/device/AutomationReceiver.java tests/device/RemoteControlReceiver.java
# Include app classes at compile time; the target APK supplies them at runtime.
mkdir "$scratch/app-classes"
find src -name '*.java' -print > "$scratch/sources"
javac --release 8 -cp "$android_jar" -d "$scratch/app-classes" "@$scratch/sources"
jar cf "$scratch/app.jar" -C "$scratch/app-classes" .
apk="$scratch/app.jar"
compile runner tests/device/runner.xml tests/device/HdmiReplay.java tests/device/ExternalActivity.java
"$adb" -s "$serial" shell settings put global overlay_display_devices '1280x720/160'
"$adb" -s "$serial" shell settings put secure enabled_accessibility_services dev.hlauncher.mirror/.TouchService
"$adb" -s "$serial" shell settings put secure accessibility_enabled 1
"$adb" -s "$serial" shell input keyevent KEYCODE_WAKEUP
"$adb" -s "$serial" shell wm dismiss-keyguard
result=$("$adb" -s "$serial" shell am instrument -w dev.hlauncher.mirror.test/dev.hlauncher.mirror.HdmiReplay)
echo "$result"
[[ "$result" == *"PASS:"* && "$result" != *"FAIL:"* ]]
