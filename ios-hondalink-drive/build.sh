#!/bin/bash
# A personally sideloaded IPA; Sideloadly supplies the device provisioning/signing.
set -euo pipefail
[[ $# == 1 ]] || { echo "Usage: $0 /absolute/output/directory"; exit 2; }
source_dir="$(cd "$(dirname "$0")" && pwd)"
output_dir=$1
[[ $output_dir == /* ]] || { echo 'Use an explicit absolute output directory.'; exit 2; }
mkdir -p "$output_dir"
staging=$(mktemp -d "${TMPDIR:-/tmp}/hondalink-drive.XXXXXX")
trap 'rm -rf "$staging"' EXIT
app="$staging/Payload/HondaLinkDrive.app"
mkdir -p "$app" "$staging/modules"
cp "$source_dir/Info.plist" "$app/Info.plist"
plutil -replace CFBundleIdentifier -string dev.hlauncher.hondalinkdrive "$app/Info.plist"
plutil -replace CFBundleExecutable -string HondaLinkDrive "$app/Info.plist"
plutil -lint "$app/Info.plist"
PYTHONDONTWRITEBYTECODE=1 python3 "$source_dir/generate-vehicle.py" > "$app/Vehicle.json"
xcrun swift -module-cache-path "$staging/modules" "$source_dir/tools/make-icon.swift" "$app"
spotify_sdk=${SPOTIFY_SDK_ROOT:-/Volumes/Files/Honda Radio Research/radio-research/spotify-ios-sdk/ios-sdk-5.0.1}
spotify_framework="$spotify_sdk/SpotifyiOS.xcframework/ios-arm64"
[[ -f "$spotify_framework/SpotifyiOS.framework/SpotifyiOS" ]] || { echo "Set SPOTIFY_SDK_ROOT to the extracted official Spotify iOS SDK v5.0.1"; exit 2; }
mkdir -p "$app/Frameworks"
COPYFILE_DISABLE=1 cp -R "$spotify_framework/SpotifyiOS.framework" "$app/Frameworks/"
find "$app/Frameworks" -name '._*' -delete
rm -rf "$app/Frameworks/SpotifyiOS.framework/Headers" "$app/Frameworks/SpotifyiOS.framework/Modules"
cp "$spotify_sdk/Licenses/MPMessagePack-LICENSE.md" "$app/Spotify-Third-Party-Notices.txt"
codesign --force --sign - "$app/Frameworks/SpotifyiOS.framework"
sdk=$(xcrun --sdk iphoneos --show-sdk-path)
xcrun --sdk iphoneos swiftc -O -sdk "$sdk" -target arm64-apple-ios26.0 \
    -F "$spotify_framework" -framework SpotifyiOS -Xlinker -ObjC -Xlinker -rpath -Xlinker @executable_path/Frameworks \
    -module-cache-path "$staging/modules" -module-name HondaLinkDrive \
    "$source_dir"/*.swift -o "$app/HondaLinkDrive"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
(cd "$staging" && zip -qr HondaLinkDrive.ipa Payload)
unzip -t "$staging/HondaLinkDrive.ipa"
cp "$staging/HondaLinkDrive.ipa" "$output_dir/HondaLinkDrive-0.4.0.ipa"
shasum -a 256 "$output_dir/HondaLinkDrive-0.4.0.ipa" > "$output_dir/SHA256SUMS"
printf '%s\n' "$output_dir/HondaLinkDrive-0.4.0.ipa"
