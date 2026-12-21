#!/bin/sh
# Pin the interpreter as well as the wheels. Homebrew libraries can require a newer macOS.
set -eu
cd "$(dirname "$0")/.."
if [ "$(uname -s)-$(uname -m)" != Darwin-arm64 ]; then
    echo "Build on an Apple Silicon Mac." >&2
    exit 1
fi
mkdir -p output/python-source
archive=output/runtime-full.tar.zst
url='https://github.com/astral-sh/python-build-standalone/releases/download/20260623/cpython-3.13.14%2B20260623-aarch64-apple-darwin-pgo%2Blto-full.tar.zst'
sha256=3caf9b0084fdbedc6da1c96a53c020f4a0bce35aab15e63e0e0c62ae450b4d7b
if [ ! -f "$archive" ]; then
    curl --fail --location --proto '=https' --output "$archive.download" "$url"
    mv "$archive.download" "$archive"
fi
echo "$sha256  $archive" | shasum -a 256 --check
tar -xf "$archive" -C output/python-source python/install python/licenses
output/python-source/python/install/bin/python3 -m venv output/build-runtime
output/build-runtime/bin/python -m pip install --disable-pip-version-check -r macos/requirements-build.txt
output/build-runtime/bin/python -m pip check
