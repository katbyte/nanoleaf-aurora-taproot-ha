#!/usr/bin/env bash
# Makes a release's files in dist/: the integration as a zip, its checksum, and the tag's part of the changelog as the notes. It stops when the tag,
# the manifest's version and the changelog do not agree. Run from the top of the repo: release-files.sh v1.2.3
set -euo pipefail

tag=${1:?usage: release-files.sh v1.2.3}
from=custom_components/nanoleaf_aurora

version=$(jq -r .version "$from/manifest.json")
[ "v$version" = "$tag" ] || { echo "the manifest says $version, the tag says $tag"; exit 1; }

rm -rf dist && mkdir -p dist

awk -v tag="$tag" '$1 == "##" { on = ($2 == tag); next } on' CHANGELOG.md > dist/notes.md
grep -q '[^[:space:]]' dist/notes.md || { echo "CHANGELOG.md has nothing under $tag"; exit 1; }

# the integration's own files sit at the top of the zip, so it unpacks straight into custom_components/nanoleaf_aurora
(cd "$from" && zip -q -r -X "$OLDPWD/dist/nanoleaf_aurora.zip" . -x '*__pycache__*' '*.pyc')

(cd dist && shasum -a 256 nanoleaf_aurora.zip > checksums.txt)
