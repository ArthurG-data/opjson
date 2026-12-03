#!/usr/bin/env bash
# Build the release files and attach them to the GitHub release of a tag, creating the release if it is missing.
#
#     tools/release.sh v0.3.1 [<commit>]
#
# A pushed tag, or a release published in the UI, already exists: its files are replaced (--clobber, so a second
# run is safe). A new version from CI does not: the release is created at <commit>, which also creates its tag.
# Needs uv, gh, GH_TOKEN and the whole git history. build.py stamps the release with the version from the tag and
# the day the data last changed.
set -euo pipefail
cd "$(dirname "$0")/.."

TAG=$1
TARGET=${2:-}
uv run python tools/build.py --version "${TAG#v}"
# SHA256SUMS lists every asset build.py wrote, so a file an older build left in dist/ is not attached.
files=(dist/SHA256SUMS)
while read -r _ name; do
    files+=("dist/$name")
done < dist/SHA256SUMS
if gh release view "$TAG" > /dev/null 2>&1; then
    gh release upload "$TAG" "${files[@]}" --clobber
else
    gh release create "$TAG" "${files[@]}" --generate-notes ${TARGET:+--target "$TARGET"}
fi
