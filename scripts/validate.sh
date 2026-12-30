#!/usr/bin/env bash
# validate.sh [CHECK...] - the static checks, all of them by default.
#
# Each holds this repository to the flagship's release sources.lock pins, so a
# number measured here is a number of the same server, the same weights and
# the same load the flagship measures with:
#   pins    the model server's and the load generator's images in images.lock
#           are the ones the release pins (airgap/images.txt, images-gpu.txt)
#   models  a model the release's models.lock also names has the same line here
#   args    the model server's arguments are the release's CPU server's
#           (manifests/inference/llama.yaml), but for the model's path and name
#   deploy  every image a manifest under deploy/ names is pinned by digest and
#           is one images.lock names
#   kind    cluster/kind.yaml starts the node image images.lock pins
#   private no file names a machine of the workstation's or its domain, or
#           holds an address in a private range (scripts/private_check.py,
#           which also runs over a series before it is committed here)
#   plan    every workstation plan serves with the release's GPU server's
#           arguments (manifests/inference/llama-gpu.yaml), but for the
#           model's path and name, and runs the images images.lock pins
#   carry   workstation/boundary/carry.lock names what line 2's release would
#           fetch, by that release's own pins, and nothing else
#   line2   line 2's plans are three series of one plan, of the release
#           sources.lock names `boundary`, with its GPU server
#           (scripts/line2_static.py has both)
#   metal   the comparison of Metal and CUDA asks the release's own planted
#           tasks with its seeds and settings, by one rule and in plans that
#           are alike on both machines (scripts/line2_static.py too)
#   questions  the two questions on one Mac (ADR 8) change one thing each, and
#           ask the rest as the comparison does (scripts/line2_static.py too)
#   long    the question on a long context (ADR 9): its text is the one its
#           rule pins and has no word of the rule's list, and its two sides
#           differ in the text alone (scripts/line2_static.py too)
#   second  the same question of a second model (ADR 11): its rule, its trial
#           and its plans are ADR 9's but for what that decision names
#           (scripts/line2_static.py too)
#   versions  the question on two versions of one model (ADR 10): both files
#           are the publisher's own, compressed alike, and the plans differ in
#           the model alone (scripts/line2_static.py too)
#   files   the three choices of a model file (ADR 13): the four files are the
#           publisher's own, compressed as the rule says, and the plans differ
#           in the model alone (scripts/line2_static.py too)
#   agents  how many agents one machine holds (ADR 12): the plans ask what the
#           rule and the decision say, and serve as the plans before them
#           (scripts/line2_static.py too)
# tests/static-plants.tsv breaks each of them; each must notice.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FLAGSHIP="${FLAGSHIP:-$("$ROOT/scripts/sources.sh" path flagship)}"
failed=0
pass() { printf 'PASS  %s: %s\n' "$check" "$*"; }
fail() { printf 'FAIL  %s: %s\n' "$check" "$*"; failed=1; }
pin() { sed -n "s/^$1=//p" "$ROOT/images.lock"; }

check_pins() {
  local name want got
  for name in LLAMA_CPU_IMAGE:airgap/images.txt:'ghcr.io/ggml-org/llama.cpp:server-b' \
              LLAMA_CUDA_IMAGE:airgap/images-gpu.txt:'ghcr.io/ggml-org/llama.cpp:server-cuda-b' \
              PYTHON_IMAGE:airgap/images.txt:'docker.io/library/python:' \
              BUSYBOX_IMAGE:airgap/images.txt:'docker.io/library/busybox:'; do
    IFS=: read -r var file prefix <<<"$name"
    want="$(grep -F "$prefix" "$FLAGSHIP/$file" | grep -v '^#' | head -n 1)"
    got="$(pin "$var")"
    if [ -n "$want" ] && [ "$got" = "$want" ]; then
      pass "$var is the release's $file pin"
    else
      fail "$var is '$got'; the release's $file pins '$want'"
    fi
  done
}

check_models() {
  local line name theirs n=0
  # Every line, the release's or this repository's: a name, the publisher's
  # file at a 40-hex revision, its sha256, a permissive OSI licence, and the
  # flagship's image digest or `unpinned` (weights pinned by their sha256,
  # with no image CI rebuilds).
  if python3 -I - "$ROOT/models.lock" <<'PY'
import re, sys
bad = 0
for n, line in enumerate(open(sys.argv[1]), 1):
    if not line.strip() or line.lstrip().startswith("#"):
        continue
    f = line.split()
    ok = (len(f) == 5
          and re.fullmatch(r"[a-z0-9][a-z0-9.-]*", f[0])
          and re.fullmatch(r"https://huggingface\.co/[\w.-]+/[\w.-]+/resolve/[0-9a-f]{40}/[\w.-]+\.gguf", f[1])
          and re.fullmatch(r"[0-9a-f]{64}", f[2])
          and f[3] in ("Apache-2.0", "MIT", "BSD-2-Clause", "BSD-3-Clause")
          and (f[4] == "unpinned" or re.fullmatch(r"sha256:[0-9a-f]{64}", f[4])))
    if not ok:
        bad += 1
        print("FAIL  models: line %d is not 'name url-at-revision sha256 licence digest-or-unpinned': %s" % (n, line.strip()[:120]))
sys.exit(1 if bad else 0)
PY
  then
    pass "every line names a file at a pinned revision, its sha256, a permissive licence and a digest or unpinned"
  else
    failed=1
  fi
  while read -r line; do
    case "$line" in ''|'#'*) continue ;; esac
    name="${line%% *}"
    theirs="$(grep -E "^$name " "$FLAGSHIP/models/models.lock" || true)"
    [ -n "$theirs" ] || continue
    n=$((n + 1))
    if [ "$line" = "$theirs" ]; then
      pass "$name is the release's line, byte for byte"
    else
      fail "$name differs from the release's models.lock line"
    fi
  done <"$ROOT/models.lock"
  [ "$n" -gt 0 ] || fail "models.lock shares no model with the release"
}

check_args() {
  python3 -I - "$FLAGSHIP/manifests/inference/llama.yaml" "$ROOT/deploy/model-server.yaml" <<'PY' || failed=1
import re, sys
def args(path):
    m = re.search(r'args: \[(.*?)\]', open(path).read(), re.S)
    a = re.findall(r'"([^"]*)"', m.group(1)) if m else []
    # The model's path and the name it answers to are the only values allowed to differ.
    for flag in ("-m", "--alias"):
        if flag in a:
            a[a.index(flag) + 1] = "*"
    return a
theirs, ours = args(sys.argv[1]), args(sys.argv[2])
if theirs and ours == theirs:
    print("PASS  args: the model server's arguments are the release's CPU server's: " + " ".join(ours))
else:
    print("FAIL  args: the model server's arguments %s differ from the release's %s" % (ours, theirs))
    sys.exit(1)
PY
}

check_deploy() {
  local f img n=0
  for f in "$ROOT"/deploy/*.yaml; do
    while read -r img; do
      n=$((n + 1))
      case "$img" in *@sha256:*) ;; *) fail "$(basename "$f"): $img is not pinned by digest"; continue ;; esac
      if grep -qxF "$img" <(sed -n 's/^[A-Z0-9_]*_IMAGE=//p' "$ROOT/images.lock"); then
        pass "$(basename "$f"): $img is pinned in images.lock"
      else
        fail "$(basename "$f"): $img is not an image images.lock names"
      fi
    done < <(sed -n 's/^[[:space:]]*-\{0,1\}[[:space:]]*image:[[:space:]]*\([^[:space:]]*\).*/\1/p' "$f")
  done
  [ "$n" -gt 0 ] || fail "no image found under deploy/"
}

check_kind() {
  local node
  node="$(sed -n 's/^[[:space:]]*image:[[:space:]]*//p' "$ROOT/cluster/kind.yaml")"
  if [ -n "$node" ] && [ "$node" = "$(pin KIND_NODE_IMAGE)" ]; then
    pass "cluster/kind.yaml starts the node image images.lock pins"
  else
    fail "cluster/kind.yaml starts '$node'; images.lock pins '$(pin KIND_NODE_IMAGE)'"
  fi
}

check_plan() {
  local f n=0
  for f in "$ROOT"/workstation/plans/*.json; do
    [ -e "$f" ] || continue
    n=$((n + 1))
    if python3 -I - "$FLAGSHIP/manifests/inference/llama-gpu.yaml" "$f" "$ROOT/images.lock" <<'PY'
import json, re, sys
m = re.search(r'args: \[(.*?)\]', open(sys.argv[1]).read(), re.S)
theirs = re.findall(r'"([^"]*)"', m.group(1)) if m else []
plan = json.load(open(sys.argv[2]))
ours = list(plan["server"]["args"])
# The comparison of Metal and CUDA (ADR 7) gives the release's one slot of
# 8192 tokens, as line 2 does; the `metal` check holds the rest of it.
if any(u.get("evals") for u in plan["units"]):
    for flag, value in (("-c", "8192"), ("-np", "1")):
        theirs[theirs.index(flag) + 1] = value
for a in (theirs, ours):
    for flag in ("-m", "--alias"):
        if flag in a:
            a[a.index(flag) + 1] = "*"
pins = dict(re.findall(r"^([A-Z0-9_]+_IMAGE)=(\S+)$", open(sys.argv[3]).read(), re.M))
bad = []
if not theirs or ours != theirs:
    bad.append("its server's arguments %s are not the release's GPU server's %s" % (ours, theirs))
# A unit may add where a mixture of experts keeps its experts and how the
# weights are read in, each once, and nothing else (workstation/run_series.py).
allowed = {"--n-cpu-moe": r"[0-9]{1,3}", "--load-mode": r"none|mmap"}
for u in plan["units"]:
    extra = u.get("server_extra_args", [])
    flags = extra[::2] if isinstance(extra, list) else [None]
    if not isinstance(extra, list) or len(extra) % 2 or any(
            f not in allowed or flags.count(f) > 1 or not isinstance(v, str) or not re.fullmatch(allowed[f], v)
            for f, v in zip(flags, extra[1::2])):
        bad.append("unit %s adds %s to the release's server arguments: only --n-cpu-moe N and --load-mode none|mmap"
                   % (u.get("id"), extra))
if plan["images"]["server"] != pins.get("LLAMA_CUDA_IMAGE"):
    bad.append("its server image is not LLAMA_CUDA_IMAGE")
if plan["images"]["client"] != pins.get("PYTHON_IMAGE"):
    bad.append("its client image is not PYTHON_IMAGE")
for b in bad:
    print("FAIL  plan: %s: %s" % (sys.argv[2].rsplit("/", 1)[-1], b))
sys.exit(1 if bad else 0)
PY
    then
      pass "$(basename "$f"): the release's GPU server's arguments, and the images images.lock pins"
    else
      failed=1
    fi
  done
  [ "$n" -gt 0 ] || fail "no plan under workstation/plans"
  # A Mac's plans (ADR 5): the release's GPU server's arguments, llama.cpp's
  # own macOS arm64 release of images.lock's tag by the sha256
  # mac/fetch-llama.sh pins, the station client's Python, and models
  # models.lock names.
  for f in "$ROOT"/mac/plans/*.json; do
    [ -e "$f" ] || continue
    if python3 -I - "$FLAGSHIP/manifests/inference/llama-gpu.yaml" "$f" "$ROOT/images.lock" "$ROOT/mac/fetch-llama.sh" "$ROOT/models.lock" <<'PY'
import json, re, sys
m = re.search(r'args: \[(.*?)\]', open(sys.argv[1]).read(), re.S)
theirs = re.findall(r'"([^"]*)"', m.group(1)) if m else []
plan = json.load(open(sys.argv[2]))
ours = list(plan["server"]["args"])
# The comparison of Metal and CUDA (ADR 7) gives the release's one slot of
# 8192 tokens, as line 2 does; the `metal` check holds the rest of it. The
# question on a long context (ADR 9, and ADR 11 of a second model) has a slot
# its text fits in; `long` and `second` hold the rest of that.
context = "40960" if plan.get("rule") in ("mac-questions/long-context.json", "mac-questions/long-context-granite.json") else "8192"
if any(u.get("evals") for u in plan["units"]):
    for flag, value in (("-c", context), ("-np", "1")):
        theirs[theirs.index(flag) + 1] = value
# One side of ADR 8's second question thinks; the `questions` check holds which.
if plan.get("rule") == "mac-questions/thinking.json" and ours[-6:-4] == ["--reasoning", "on"]:
    ours[-5] = "off"
for a in (theirs, ours):
    for flag in ("-m", "--alias"):
        if flag in a:
            a[a.index(flag) + 1] = "*"
cuda = re.search(r"^LLAMA_CUDA_IMAGE=.*:server-cuda-(b[0-9]+)@", open(sys.argv[3]).read(), re.M)
fetch = open(sys.argv[4]).read()
pin = re.search(r"^SHA256=([0-9a-f]{64})$", fetch, re.M)
ftag = re.search(r"^TAG=(b[0-9]+)$", fetch, re.M)
pyimg = re.search(r"^PYTHON_IMAGE=.*/python:([0-9]+\.[0-9]+)-", open(sys.argv[3]).read(), re.M)
lock = {l.split()[0] for l in open(sys.argv[5]) if l.strip() and not l.lstrip().startswith("#")}
build = plan["server"].get("build", {})
bad = []
if not theirs or ours != theirs:
    bad.append("its server's arguments %s are not the release's GPU server's %s" % (ours, theirs))
if any(u.get("server_extra_args") for u in plan["units"]):
    bad.append("a unit adds server arguments: a Mac plan serves with the release's alone")
if not cuda or build.get("tag") != cuda.group(1):
    bad.append("its server is built from %s, not images.lock's tag" % build.get("tag"))
if not ftag or not cuda or ftag.group(1) != cuda.group(1):
    bad.append("mac/fetch-llama.sh's tag is not images.lock's")
if not pin or plan["server"].get("archive_sha256") != pin.group(1):
    bad.append("its server's release archive is not pinned by mac/fetch-llama.sh's sha256")
tag = build.get("tag")
if build.get("url") != "https://github.com/ggml-org/llama.cpp/releases/download/%s/llama-%s-bin-macos-arm64.tar.gz" % (tag, tag):
    bad.append("its server's release is not llama.cpp's own macOS arm64 asset of its tag")
if not pyimg or plan["client"].get("python_version") != pyimg.group(1):
    bad.append("its client's Python %s is not the station client's" % plan["client"].get("python_version"))
if not all(p.startswith("/Users/Shared/bench/") for p in (plan["server"]["binary"], plan["server"]["archive"], plan["server"]["dir"], plan["client"]["python"],
                                                       plan["models_dir"], plan["flagship"]["dir"], plan["flagship"]["archive"])):
    bad.append("a path is outside /Users/Shared/bench")
for u in plan["units"]:
    if u["model"] not in lock:
        bad.append("unit %s serves %s, which models.lock does not name" % (u["id"], u["model"]))
for b in bad:
    print("FAIL  plan: mac/%s: %s" % (sys.argv[2].rsplit("/", 1)[-1], b))
sys.exit(1 if bad else 0)
PY
    then
      pass "mac/$(basename "$f"): the release's GPU server's arguments, llama.cpp's release of its tag, pinned"
    else
      failed=1
    fi
  done
}

check_carry() { check_line2; }
check_metal() { check_line2; }
check_questions() { check_line2; }
check_long() { check_line2; }
check_second() { check_line2; }
check_versions() { check_line2; }
check_files() { check_line2; }
check_agents() { check_line2; }
check_line2() {
  # Verified here, on first use: only these seven read the release line 2 runs.
  BOUNDARY="${BOUNDARY:-$("$ROOT/scripts/sources.sh" path boundary)}" || { fail "the release line 2 runs is not verified"; return; }
  python3 -I "$ROOT/scripts/line2_static.py" "$check" "$BOUNDARY" || failed=1
}

check_private() {
  python3 -I "$ROOT/scripts/private_check.py" "$ROOT" || failed=1
}

all=(pins models args deploy kind plan carry line2 metal questions long second versions files agents private)
for check in "${@:-${all[@]}}"; do
  if [[ " ${all[*]} " != *" $check "* ]]; then
    echo "no check named $check (checks: ${all[*]})" >&2
    exit 2
  fi
  case "$check" in
    pins) check_pins ;;
    models) check_models ;;
    args) check_args ;;
    deploy) check_deploy ;;
    kind) check_kind ;;
    plan) check_plan ;;
    carry) check_carry ;;
    line2) check_line2 ;;
    metal) check_metal ;;
    questions) check_questions ;;
    long) check_long ;;
    second) check_second ;;
    versions) check_versions ;;
    files) check_files ;;
    agents) check_agents ;;
    private) check_private ;;
  esac
done
exit "$failed"
