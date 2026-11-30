#!/bin/bash
# Build from the checked-out commit, independently of uncommitted local files.
set -euo pipefail
[[ $# == 3 && $EUID == 0 ]] || {
  echo 'Usage: sudo bash scripts/build_carhome_pi2_image.sh BASE.img OUTPUT.img COUNTRY'
  exit 2
}
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
commit=$(git -c safe.directory="$repo" -C "$repo" rev-parse HEAD)
snapshot=$(mktemp -d)
trap 'rm -r -- "$snapshot"' EXIT
git -c safe.directory="$repo" -C "$repo" archive "$commit" | tar -xC "$snapshot"
export HLAUNCHER_BUILD_COMMIT="$commit" HLAUNCHER_ANDROID_AUTO_TESTS=ON
unshare --mount --propagation private bash "$snapshot/scripts/build_btt_image.sh" "$@"
