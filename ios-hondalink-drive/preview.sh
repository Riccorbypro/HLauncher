#!/bin/bash
set -euo pipefail
[[ $# == 1 && $1 == /* ]] || { echo "Usage: $0 /absolute/preview/output"; exit 2; }
source_dir="$(cd "$(dirname "$0")" && pwd)"
output_dir=$1
mkdir -p "$output_dir"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/hondalink-drive-render.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
app="$scratch/HondaLink Drive Preview.app"
mkdir -p "$app/Contents/MacOS" "$scratch/modules"
sdk=$(xcrun --sdk macosx --show-sdk-path)
xcrun swiftc -D DRIVE_RENDER -target arm64-apple-ios26.0-macabi -sdk "$sdk" \
 -F "$sdk/System/iOSSupport/System/Library/Frameworks" -I "$sdk/System/iOSSupport/usr/include" \
 -L "$sdk/System/iOSSupport/usr/lib" -module-cache-path "$scratch/modules" \
 "$source_dir"/*.swift "$source_dir/tests/PreviewApp.swift" -o "$app/Contents/MacOS/DrivePreview"
python3 - "$app/Contents/Info.plist" <<'PY'
import plistlib,sys
info=dict(CFBundleIdentifier='dev.hlauncher.drivepreview',CFBundleExecutable='DrivePreview',CFBundleName='HondaLink Drive Preview',
          CFBundlePackageType='APPL',CFBundleVersion='1',LSMinimumSystemVersion='26.0',
          NSPrincipalClass='UIApplication',UIApplicationSceneManifest=dict(UIApplicationSupportsMultipleScenes=True,
          UISceneConfigurations={'UIWindowSceneSessionRoleApplication':[dict(UISceneDelegateClassName='RenderSceneDelegate')]}))
with open(sys.argv[1],'wb') as f:plistlib.dump(info,f)
PY
mkdir -p "$app/Contents/Resources"
PYTHONDONTWRITEBYTECODE=1 python3 "$source_dir/generate-vehicle.py" > "$app/Contents/Resources/Vehicle.json"
codesign --force --sign - "$app"
"$app/Contents/MacOS/DrivePreview" --preview "$output_dir"
