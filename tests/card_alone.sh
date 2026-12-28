#!/usr/bin/env bash
# card_alone.sh - workstation/card_alone.py, which fails a unit whose card was
# not the series' alone, on units made up here and on every published unit:
#   - a card with only the series' server on it passes;
#   - memory in use before the server started, or the card busy then, fails;
#   - the card's memory moving inside the measured window (a second user)
#     fails, and moving only outside it (the server loading) does not;
#   - a unit with no measured call, or too few samples in its window, fails;
#   - a unit of evals has no calls.jsonl: its window is the harness's own, from
#     client.json, and a second user inside it fails the unit all the same;
#   - samples that are not nvidia-smi's (a Mac's) are not checked;
#   - every unit published under results/line1, power-curve, quant-bridge,
#     granite-curve and qwen3-ladder passes.
# tests/card-alone-plants.tsv breaks the check in turn; this test must notice.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap '/bin/rm -rf "$work"' EXIT
fails=0
pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; fails=$((fails + 1)); }

# make DIR FIRST_MIB FIRST_UTIL INSIDE_MIBS: a unit whose measured window is
# 100 s long, from 10 s after the first sample; one sample every half second.
# INSIDE_MIBS is a list the samples inside the window take in turn; outside
# it the memory is 9000 MiB (the server loaded), or FIRST_MIB at the first.
make() {
  python3 -I - "$@" <<'PY'
import json, os, sys
d, first_mib, first_util, inside = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), [int(x) for x in sys.argv[4].split(",")]
os.makedirs(d)
t0 = 1795000000.0
head = ("timestamp, power.draw [W], power.limit [W], clocks.current.sm [MHz], clocks.current.memory [MHz], "
        "temperature.gpu, utilization.gpu [%], memory.used [MiB], memory.total [MiB], pcie.link.gen.current, "
        "pcie.link.width.current, pcie.link.gen.max, pcie.link.width.max")
import datetime
with open(os.path.join(d, "gpu-samples.csv"), "w") as f:
    f.write(head + "\n")
    k = 0
    for i in range(240):
        t = t0 + i * 0.5
        if i == 0:
            mib, util = first_mib, first_util
        elif 10 <= t - t0 <= 110:
            mib, util = inside[k % len(inside)], 60
            k += 1
        else:
            mib, util = 9000, 5
        ts = datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y/%m/%d %H:%M:%S.%f")[:-3]
        f.write("%s, 300.00, 450.00, 2520, 10501, 50.00, %d, %d, 24564, 4, 8, 4, 16\n" % (ts, util, mib))
with open(os.path.join(d, "calls.jsonl"), "w") as f:
    f.write(json.dumps({"type": "start"}) + "\n")
    f.write(json.dumps({"type": "call", "level": None, "start_unix": t0 + 2, "s": 1.0}) + "\n")
    if inside != [0]:
        f.write(json.dumps({"type": "call", "level": 1, "start_unix": t0 + 10, "s": 50.0}) + "\n")
        f.write(json.dumps({"type": "call", "level": 1, "start_unix": t0 + 60, "s": 50.0}) + "\n")
    f.write(json.dumps({"type": "end"}) + "\n")
PY
}
check() { python3 -I "$ROOT/workstation/card_alone.py" "$1" >"$work/out.txt" 2>&1; }

make "$work/clean" 2000 0 9000,9010,9000
if check "$work/clean" && grep -q "PASS" "$work/out.txt"; then
  pass "a card with only the series' server on it passes"
else
  fail "a clean unit: $(cat "$work/out.txt")"
fi
make "$work/before-mem" 5000 0 9000
make "$work/before-busy" 2000 40 9000
if ! check "$work/before-mem" && grep -q "before the server started" "$work/out.txt" \
   && ! check "$work/before-busy" && grep -q "busy before the server started" "$work/out.txt"; then
  pass "memory in use, or the card busy, before the server started fails the unit"
else
  fail "a card in use before the server: $(cat "$work/out.txt")"
fi
make "$work/second" 2000 0 9000,9000,9600,9600
if ! check "$work/second" && grep -q "moved by 600 MiB inside the measured window" "$work/out.txt"; then
  pass "a second user taking memory inside the measured window fails the unit"
else
  fail "a second user inside the window: $(cat "$work/out.txt")"
fi
make "$work/edge" 2000 0 9200
if check "$work/edge"; then
  pass "the server's memory outside the measured window (loading, unloading) does not fail the unit"
else
  fail "memory moving only outside the window: $(cat "$work/out.txt")"
fi
make "$work/nocall" 2000 0 0
if ! check "$work/nocall" && grep -q "no measured call" "$work/out.txt"; then
  pass "a unit with no measured call fails: the check fails closed"
else
  fail "a unit with no measured call: $(cat "$work/out.txt")"
fi
make "$work/short" 2000 0 9000
python3 -I - "$work/short/calls.jsonl" <<'PY'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
first = min(r["start_unix"] for r in rows if r.get("level") is not None)
for r in rows:
    if r.get("level") is not None:
        r["start_unix"], r["s"] = first, 1.0
open(sys.argv[1], "w").write("".join(json.dumps(r) + "\n" for r in rows))
PY
if ! check "$work/short" && grep -q "samples inside the measured window" "$work/out.txt"; then
  pass "too few samples inside the measured window fails the unit"
else
  fail "a window with too few samples: $(cat "$work/out.txt")"
fi
for d in clean second; do
  cp -R "$work/$d" "$work/evals-$d" && /bin/rm -f "$work/evals-$d/calls.jsonl"
  printf '{"start_unix": 1795000010.0, "end_unix": 1795000110.0}\n' >"$work/evals-$d/client.json"
done
if check "$work/evals-clean" && ! check "$work/evals-second" && grep -q "moved by 600 MiB inside the measured window" "$work/out.txt"; then
  pass "a unit of evals is held to the harness's own window"
else
  fail "a unit of evals: $(cat "$work/out.txt")"
fi
mkdir -p "$work/mac"
printf 'unix, input_w, battery_w, gpu_util, gpu_mem\n1795000000.0, 60, 0, 50, 4000\n' >"$work/mac/gpu-samples.csv"
printf '{"type": "start"}\n{"type": "end"}\n' >"$work/mac/calls.jsonl"
if check "$work/mac"; then
  pass "samples that are not nvidia-smi's are not checked here"
else
  fail "a Mac's samples: $(cat "$work/out.txt")"
fi
units=("$ROOT"/results/{line1,power-curve,quant-bridge,granite-curve,qwen3-ladder}/*/units/*)
if python3 -I "$ROOT/workstation/card_alone.py" "${units[@]}" >"$work/out.txt" 2>&1; then
  pass "every published unit of line 1 and of the station's four lines (${#units[@]}) had the card to itself"
else
  fail "a published unit: $(grep FAIL "$work/out.txt" | head -3 | tr '\n' ' ')"
fi
[ "$fails" -eq 0 ]
