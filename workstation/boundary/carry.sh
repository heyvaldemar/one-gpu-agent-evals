#!/usr/bin/env bash
# carry.sh DIR [SKIP-REGEX] - fetch what carry.lock names into DIR, on a machine
# with a way out, the way run_boundary.py reads it inside the closed one.
#
# Every image whole, every platform of its index, its digest kept, as an OCI
# archive; one published with Docker's own manifest types as a tar of skopeo's
# dir: layout, since an OCI archive cannot hold it without changing the digest.
# Every file by its sha256. A file of an OCI artifact (a chart) is its layer,
# fetched the same way. What is in DIR already and is the pinned one stays.
# SKIP-REGEX: not the rows it matches (CI has no use for the CUDA image).
#
# Needs skopeo, curl, tar and sha256sum. It logs in nowhere.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR="${1:?usage: carry.sh DIR [SKIP-REGEX]}"
SKIP="${2:-}"
mkdir -p "$DIR"
is() { [ -f "$1" ] && [ "$(sha256sum "$1" | cut -d' ' -f1)" = "$2" ]; }
# skopeo asks a registry again on its own; a whole copy that broke off is
# asked again here.
copy() { skopeo copy --retry-times 5 "$@" >/dev/null || { sleep 10; skopeo copy --retry-times 5 "$@" >/dev/null; }; }

while read -r kind a b c _; do
  case "$kind" in ''|'#'*) continue ;; esac
  [ -n "$SKIP" ] && grep -qE -- "$SKIP" <<<"$a" && continue
  if [ "$kind" = image ]; then
    name="${a%@*}" digest="${a#*@}"
    out="$DIR/l2-$(basename "${name%:*}")-${name##*:}.tar"
    [ -f "$out" ] && { echo "here already: $out"; continue; }
    src="docker://${name%:*}@$digest"
    # Read whole, then matched: grep -q on the pipe would end it early, and
    # under pipefail that reads as a failure.
    top="$(skopeo inspect --retry-times 5 --raw "$src")"
    if [[ "$top" == *application/vnd.docker.distribution* ]]; then
      rm -rf "$out.d"
      copy --all --preserve-digests "$src" "dir:$out.d"
      tar -cf "$out.partial" -C "$out.d" . && rm -rf "$out.d"
    else
      rm -f "$out.partial"
      copy --all --preserve-digests "$src" "oci-archive:$out.partial"
    fi
    mv "$out.partial" "$out"
    echo "fetched $name"
  else
    url="$b" sha="$c" out="$DIR/$a"
    is "$out" "$sha" && { echo "here already: $out"; continue; }
    if [ "${url#oci://}" != "$url" ]; then
      rm -rf "$out.d"
      copy "docker://${url#oci://}" "dir:$out.d"
      cp "$out.d/$sha" "$out.partial" && rm -rf "$out.d"
    else
      curl -fsSL --retry 5 --retry-connrefused -o "$out.partial" "$url"
    fi
    is "$out.partial" "$sha" || { echo "$a is not the file carry.lock pins" >&2; exit 1; }
    mv "$out.partial" "$out"
    echo "fetched $a"
  fi
done <"$HERE/carry.lock"
