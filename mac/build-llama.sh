#!/usr/bin/env bash
# build-llama.sh DIR - llama.cpp's llama-server built with Metal from the tag
# the flagship's CUDA image was built from (ADR 5), into DIR, and its sha256
# printed.
#
# The tag is read from images.lock's LLAMA_CUDA_IMAGE (server-cuda-bNNNN),
# and the clone is refused unless the tag is the commit pinned below: a tag
# that moved is not the release's server. One static binary, its Metal shaders
# embedded, nothing fetched at run time (no libcurl). A Mac plan pins the
# binary's sha256; a binary built again is a new pin and a new series.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
dir="${1:?usage: build-llama.sh DIR}"
# The commit ggml-org/llama.cpp's tag b11429 names (git/ref/tags/b11429).
COMMIT=d81235049384534c167caea52b85a694f6103d14
tag="$(sed -n 's/^LLAMA_CUDA_IMAGE=.*:server-cuda-\(b[0-9]*\)@.*/\1/p' "$ROOT/images.lock")"
[ "$tag" = b11429 ] || { echo "images.lock's server is $tag; this script pins b11429's commit: move both together" >&2; exit 1; }
[ "$(uname -s)-$(uname -m)" = Darwin-arm64 ] || { echo "a Mac with Apple silicon only" >&2; exit 1; }
command -v cmake >/dev/null || { echo "cmake is not on PATH (uv tool install cmake gives one without root)" >&2; exit 1; }

src="$dir/llama.cpp-$tag"
if [ ! -d "$src/.git" ]; then
  git clone --quiet --depth 1 --branch "$tag" https://github.com/ggml-org/llama.cpp "$src"
fi
got="$(git -C "$src" rev-parse HEAD)"
[ "$got" = "$COMMIT" ] || { echo "tag $tag is $got, not the pinned $COMMIT: not building it" >&2; exit 1; }
[ -z "$(git -C "$src" status --porcelain)" ] || { echo "$src has local changes: not building it" >&2; exit 1; }

cmake -S "$src" -B "$src/build" -DCMAKE_BUILD_TYPE=Release -DGGML_METAL=ON -DGGML_METAL_EMBED_LIBRARY=ON \
  -DBUILD_SHARED_LIBS=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF >/dev/null
cmake --build "$src/build" --target llama-server -j "$(sysctl -n hw.ncpu)" >/dev/null
bin="$src/build/bin/llama-server"
# A static build links no library of llama.cpp's own; anything else it links
# is the system's.
if otool -L "$bin" | tail -n +2 | grep -vqE '^\s*/(System/Library|usr/lib)/'; then
  echo "llama-server links a library outside the system's:" >&2; otool -L "$bin" >&2; exit 1
fi
"$bin" --version 2>&1 | head -n 4
shasum -a 256 "$bin"
