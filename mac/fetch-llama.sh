#!/usr/bin/env bash
# fetch-llama.sh DIR - llama.cpp's own macOS arm64 release of the tag the
# flagship's CUDA image was built from (ADR 5), downloaded into DIR, checked
# against the sha256 pinned below and unpacked beside it.
#
# The tag is read from images.lock's LLAMA_CUDA_IMAGE (server-cuda-bNNNN).
# The pin is the archive's sha256 as GitHub lists it for the release asset; an
# archive with any other hash is deleted and nothing is unpacked. Nothing here
# runs the server: mac/run_series.py holds the unpacked directory to the
# archive file for file before it starts it.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
dir="${1:?usage: fetch-llama.sh DIR}"
TAG=b11429
SHA256=740288ec6887be94280a5dfa25b5e23a78285cab104519e6c7e218904ee82459
tag="$(sed -n 's/^LLAMA_CUDA_IMAGE=.*:server-cuda-\(b[0-9]*\)@.*/\1/p' "$ROOT/images.lock")"
[ "$tag" = "$TAG" ] || { echo "images.lock's server is $tag; this script pins $TAG's release: move both together" >&2; exit 1; }
name="llama-$TAG-bin-macos-arm64.tar.gz"
url="https://github.com/ggml-org/llama.cpp/releases/download/$TAG/$name"
mkdir -p "$dir"
if [ ! -s "$dir/$name" ] || [ "$(shasum -a 256 "$dir/$name" | cut -d' ' -f1)" != "$SHA256" ]; then
  curl -fsSL --retry 3 -o "$dir/$name.part" "$url"
  got="$(shasum -a 256 "$dir/$name.part" | cut -d' ' -f1)"
  if [ "$got" != "$SHA256" ]; then
    /bin/rm -f "$dir/$name.part"
    echo "$name is $got, not the pinned $SHA256: deleted, nothing unpacked" >&2; exit 1
  fi
  /bin/mv -f "$dir/$name.part" "$dir/$name"
fi
[ ! -e "$dir/llama-$TAG" ] || { echo "$dir/llama-$TAG exists: remove it to unpack again" >&2; exit 1; }
tar -xzf "$dir/$name" -C "$dir"
echo "$dir/$name $SHA256"
echo "$dir/llama-$TAG/llama-server $(shasum -a 256 "$dir/llama-$TAG/llama-server" | cut -d' ' -f1)"
