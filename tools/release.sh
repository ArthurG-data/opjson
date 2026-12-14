#!/usr/bin/env bash
# Build the release files (JSON, schemas, Changes.json/CHANGES.md, opjson.sqlite.gz, SHA256SUMS) and attach them
# to the GitHub release of a tag, creating the release if it is missing.
#
#     tools/release.sh v0.6.0 [<commit>]
#
# A pushed tag, or a release published in the UI, already exists: its files are replaced (--clobber, so a second
# run is safe). A new version from CI does not: the release is created at <commit>, which also creates its tag.
# Needs uv, gh, GH_TOKEN and the whole git history. build.py stamps the release with the version from the tag and
# the day the data last changed.
set -euo pipefail
cd "$(dirname "$0")/.."

TAG=$1
TARGET=${2:-}
VERSION=${TAG#v}

uv run python tools/build.py --version "$VERSION"
PREV=$(git tag -l 'v*' --sort=-v:refname 2>/dev/null | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | grep -vxF "$TAG" | head -n 1 || true)
DATE=$(python3 -c 'import json; print(json.load(open("dist/AllSets.json", encoding="utf-8"))["meta"]["date"])' 2>/dev/null || true)
uv run python tools/changelog.py ${PREV:+--since "$PREV"} --version "$VERSION" ${DATE:+--date "$DATE"}
uv run python tools/package.py

# SHA256SUMS lists every asset build.py, changelog.py and package.py wrote, so a file an older build left in dist/ is not attached.
files=(dist/SHA256SUMS)
while read -r _ name; do
    files+=("dist/$name")
done < dist/SHA256SUMS
extra=()
if [[ "$TAG" == *-* ]]; then
    extra+=(--prerelease --latest=false)
fi
if gh release view "$TAG" > /dev/null 2>&1; then
    gh release upload "$TAG" "${files[@]}" --clobber
else
    gh release create "$TAG" "${files[@]}" --generate-notes ${extra[@]+"${extra[@]}"} ${TARGET:+--target "$TARGET"}
fi
