#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 ]]; then
    echo "Usage: $0 /path/to/HLauncher-Mirror.apk" >&2
    exit 2
fi
output=$1
if [[ "$output" != /* ]]; then output="$PWD/$output"; fi
cd "$(dirname "$0")"

sdk=${ANDROID_HOME:-${ANDROID_SDK_ROOT:-"$HOME/Library/Android/sdk"}}
platform=${ANDROID_MIRROR_PLATFORM:-android-36.1}
tools="$sdk/build-tools/${ANDROID_MIRROR_BUILD_TOOLS:-36.1.0}"
android_jar="$sdk/platforms/$platform/android.jar"
key=${ANDROID_MIRROR_KEYSTORE:-"$HOME/.android/debug.keystore"}
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
mkdir "$scratch/classes" "$scratch/dex" "$scratch/assets"
cp ../LICENSE ../NOTICE "$scratch/assets/"

"$tools/aapt2" compile --dir res -o "$scratch/resources.zip"
"$tools/aapt2" link -I "$android_jar" --manifest AndroidManifest.xml \
    --java "$scratch" -A "$scratch/assets" -o "$scratch/unsigned.apk" "$scratch/resources.zip"
find src "$scratch/dev" -name '*.java' -print > "$scratch/sources"
javac --release 8 -classpath "$android_jar" -d "$scratch/classes" "@$scratch/sources"
jar cf "$scratch/classes.jar" -C "$scratch/classes" .
"$tools/d8" --min-api 30 --lib "$android_jar" --output "$scratch/dex" "$scratch/classes.jar"
(cd "$scratch/dex" && zip -q "$scratch/unsigned.apk" classes.dex)
"$tools/zipalign" -f -p 4 "$scratch/unsigned.apk" "$scratch/aligned.apk"
"$tools/apksigner" sign --ks "$key" --ks-key-alias androiddebugkey --ks-pass pass:android \
    --key-pass pass:android --v4-signing-enabled false --out "$scratch/signed.apk" "$scratch/aligned.apk"
"$tools/apksigner" verify --verbose "$scratch/signed.apk"
# APK contents only: copying macOS extended attributes can fail on the OMV SMB share.
cat "$scratch/signed.apk" > "$output"
