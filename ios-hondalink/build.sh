#!/bin/bash
set -euo pipefail
source_dir="$(cd "$(dirname "$0")" && pwd)"
output_dir="$(cd "$source_dir/.." && pwd)/dist/ios-hondalink"
mkdir -p "$output_dir"
staging="$(mktemp -d "${TMPDIR:-/tmp}/hondalink-probe.XXXXXX")"
trap 'rm -rf "$staging"' EXIT
app="$staging/Payload/HondaLinkProbe.app"
mkdir -p "$app"
cp "$source_dir/Info.plist" "$app/Info.plist"
plutil -lint "$app/Info.plist"
PYTHONDONTWRITEBYTECODE=1 python3 "$source_dir/generate-vehicle.py" > "$app/Vehicle.json"
sdk="$(xcrun --sdk iphoneos --show-sdk-path)"
mkdir -p "$staging/modules"
xcrun --sdk iphoneos swiftc -O -sdk "$sdk" -target arm64-apple-ios16.0 \
    -module-cache-path "$staging/modules" -module-name HondaLinkProbe \
    "$source_dir"/*.swift -o "$app/HondaLinkProbe"
(cd "$staging" && zip -qr "$staging/HondaLinkProbe.ipa" Payload)
unzip -t "$staging/HondaLinkProbe.ipa"
mv -f "$staging/HondaLinkProbe.ipa" "$output_dir/HondaLinkProbe.ipa"
printf '%s\n' "$output_dir/HondaLinkProbe.ipa"
