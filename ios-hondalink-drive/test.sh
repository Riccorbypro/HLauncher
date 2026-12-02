#!/bin/bash
set -euo pipefail
source_dir="$(cd "$(dirname "$0")" && pwd)"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/hondalink-drive-tests.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
mkdir "$scratch/modules"
xcrun swiftc -module-cache-path "$scratch/modules" \
    "$source_dir/HondaLink.swift" "$source_dir/Vehicle.swift" "$source_dir/RemoteInput.swift" "$source_dir/MapsLink.swift" \
    "$source_dir/tests/ProtocolTests.swift" -o "$scratch/protocol-tests"
"$scratch/protocol-tests"
plutil -lint "$source_dir/Info.plist"
bash -n "$source_dir/build.sh"

# Assert registrations in the actual manifest, not just the Swift handler.
python3 - "$source_dir/Info.plist" <<'PYTEST'
import plistlib,sys
with open(sys.argv[1], 'rb') as f: info=plistlib.load(f)
schemes={s for item in info['CFBundleURLTypes'] for s in item['CFBundleURLSchemes']}
assert {'com.honda.hondalink.connect','com.honda.hondalink.launcher','hondalinkdrive'} <= schemes
assert set(info['UISupportedExternalAccessoryProtocols']) == {'jp.co.honda.rd.dispaudio.app.generals','jp.co.honda.rd.dispaudio.app.hondalink'}
assert 'external-accessory' in info['UIBackgroundModes']
print('PASS: packaged launch registrations and accessory declarations')
PYTEST
