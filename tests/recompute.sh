#!/usr/bin/env bash
# recompute.sh - the load generator and the recomputation, against a stub
# server, in seconds.
#
# loadgen/calls.py runs the flagship's capacity.py, as released, against
# tests/stub_server.py (which answers at once and fails every seventh call),
# and scripts/recompute.py must find every reported aggregate in the call
# records. Then the records are damaged in the ways a recomputation exists to
# notice, one copy each, and every copy must be refused:
#   - a series that stopped before its end;
#   - one call's time changed;
#   - one call dropped from its level;
#   - a failed call recorded as answered.
# tests/recompute-plants.tsv breaks calls.py and recompute.py in turn; this
# test must notice each.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FLAGSHIP="${FLAGSHIP:-$("$ROOT/scripts/sources.sh" path flagship)}"
export FLAGSHIP
work="$(mktemp -d)"
trap 'kill "$stub" 2>/dev/null; rm -rf "$work"' EXIT
failed=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failed=1; }

port="$(python3 -I -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
python3 -I "$ROOT/tests/stub_server.py" "$port" &
stub=$!
disown "$stub"
for _ in $(seq 1 50); do curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1 && break; sleep 0.1; done

MODEL=stub SLOTS=1 THREADS=1 ACCELERATOR=stub MIN_SECONDS=0 \
  python3 -I "$ROOT/loadgen/calls.py" run "http://127.0.0.1:$port" "$work/capacity.json" 1,2,4 "$work/calls.jsonl" >/dev/null \
  || { fail "the load generator did not finish against the stub"; exit 1; }

if python3 -I "$ROOT/scripts/recompute.py" check "$work/capacity.json" "$work/calls.jsonl" >"$work/intact.txt"; then
  pass "every level's aggregates follow from the call records ($(grep -c '^PASS' "$work/intact.txt") levels)"
else
  fail "the intact series does not follow from its own records: $(grep '^FAIL' "$work/intact.txt" | head -1)"
fi
if python3 -I - "$work/calls.jsonl" <<'PY'
import json, sys
rs = [json.loads(l) for l in open(sys.argv[1])]
calls = [r for r in rs if r["type"] == "call" and r["level"] is not None]
sys.exit(0 if calls and any(not r["ok"] for r in calls) and any(r["ok"] for r in calls) else 1)
PY
then
  pass "the records hold answered and failed calls, so both are recomputed"
else
  fail "the stub's records hold no failed call, or no answered one"
fi

damaged() {
  local what="$1" code="$2"
  python3 -I -c "$code" "$work/calls.jsonl" "$work/damaged.jsonl"
  if python3 -I "$ROOT/scripts/recompute.py" check "$work/capacity.json" "$work/damaged.jsonl" >/dev/null; then
    fail "the recomputation accepts $what"
  else
    pass "the recomputation refuses $what"
  fi
}
damaged "a series that stopped before its end" '
import sys; ls = open(sys.argv[1]).readlines(); open(sys.argv[2], "w").writelines(ls[:-1])'
damaged "a series where the time of one call was changed" '
import json, sys
rs = [json.loads(l) for l in open(sys.argv[1])]
c = next(r for r in rs if r["type"] == "call" and r["level"] == 2 and r["ok"])
c["s"] = c["s"] * 3 + 0.5
open(sys.argv[2], "w").writelines(json.dumps(r) + "\n" for r in rs)'
damaged "a series with one call dropped from its level" '
import json, sys
rs = [json.loads(l) for l in open(sys.argv[1])]
i = next(k for k, r in enumerate(rs) if r["type"] == "call" and r["level"] == 4)
open(sys.argv[2], "w").writelines(json.dumps(r) + "\n" for k, r in enumerate(rs) if k != i)'
damaged "a series with a failed call recorded as answered" '
import json, sys
rs = [json.loads(l) for l in open(sys.argv[1])]
c = next(r for r in rs if r["type"] == "call" and r["level"] is not None and not r["ok"])
c.update(ok=True, error=None, prompt=500, completion=20)
open(sys.argv[2], "w").writelines(json.dumps(r) + "\n" for r in rs)'

# Line 1's table (ADR 1): results/line1/TABLE.md is what recompute.py set
# computes from the three series under it, every unit whole and recomputed
# from its calls; a unit with a file its SHA256SUMS does not list, or a
# record changed after it was hashed, stops the table.
if python3 -I "$ROOT/scripts/recompute.py" set "$ROOT/results/line1" 2>"$work/set.err" >"$work/table.md" \
    && cmp -s "$work/table.md" "$ROOT/results/line1/TABLE.md"; then
  pass "results/line1/TABLE.md is the table recompute.py computes from line1-2, line1-3 and line1-4"
else
  fail "results/line1/TABLE.md is not the table its series give: $(tail -1 "$work/set.err")$(diff "$work/table.md" "$ROOT/results/line1/TABLE.md" | head -4)"
fi
# Each published series ran from a plan in this repository: the plan_sha256 its
# series.json records is the sha256 of workstation/plans/<series>.json.
if out="$(python3 -I - "$ROOT" <<'PY'
import hashlib, json, os, re, sys
root = sys.argv[1]; bad = []
# A Mac series' plan is in mac/plans, the station's in workstation/plans.
for where, count in (("results/line1", 3), ("results/mac-vs-4090", 9), ("results/power-curve", 3),
                     ("results/quant-bridge", 3), ("results/granite-curve", 3), ("results/qwen3-ladder", 3),
                     ("results/mac-questions/thinking", 6)):
    top = os.path.join(root, where); seen = 0
    for s in sorted(os.listdir(top)):
        if not os.path.isdir(os.path.join(top, s)):
            continue
        seen += 1
        sj = os.path.join(top, s, "series.json")
        if not os.path.isfile(sj):
            bad.append("%s: no series.json" % s); continue
        want = json.load(open(sj)).get("plan_sha256")
        if not isinstance(want, str) or not re.fullmatch(r"[0-9a-f]{64}", want):
            bad.append("%s: series.json records no plan sha256" % s); continue
        plan = os.path.join(root, "mac/plans" if s.startswith("m4pro-") else "workstation/plans", s + ".json")
        if not os.path.isfile(plan):
            bad.append("%s: no plan of its name" % s); continue
        if hashlib.sha256(open(plan, "rb").read()).hexdigest() != want:
            bad.append("%s: plan is not the one its series.json records" % s)
    if seen != count:
        bad.append("%d series under %s, not %d" % (seen, where, count))
print("; ".join(bad)); sys.exit(1 if bad else 0)
PY
)"; then
  pass "every published series ran from the plan of its name in workstation/plans or mac/plans, by sha256"
else
  fail "a published series has no plan here that its series.json records: $out"
fi
# The Mac against the station: results/mac-vs-4090/TABLE.md is what
# recompute.py compare gives from its nine series, each unit whole and
# recomputed from its calls.
cmp_series=()
for d in "$ROOT"/results/mac-vs-4090/*/; do cmp_series+=("${d%/}"); done
if python3 -I "$ROOT/scripts/recompute.py" compare "${cmp_series[@]}" 2>"$work/cmp.err" >"$work/cmp.md" \
    && cmp -s "$work/cmp.md" "$ROOT/results/mac-vs-4090/TABLE.md"; then
  pass "results/mac-vs-4090/TABLE.md is the table recompute.py compare computes from its ${#cmp_series[@]} series"
else
  fail "results/mac-vs-4090/TABLE.md is not the table its series give: $(tail -1 "$work/cmp.err")$(diff "$work/cmp.md" "$ROOT/results/mac-vs-4090/TABLE.md" | head -4)"
fi
# The station's lines of three series each: results/<line>/TABLE.md is what
# recompute.py units gives from the series under it, each unit done, whole
# and recomputed from its calls.
for line in power-curve quant-bridge granite-curve qwen3-ladder; do
  if python3 -I "$ROOT/scripts/recompute.py" units "$ROOT/results/$line/$line-1" "$ROOT/results/$line/$line-2" \
      "$ROOT/results/$line/$line-3" 2>"$work/$line.err" >"$work/$line.md" \
      && cmp -s "$work/$line.md" "$ROOT/results/$line/TABLE.md"; then
    pass "results/$line/TABLE.md is the table recompute.py units computes from $line-1, -2 and -3"
  else
    fail "results/$line/TABLE.md is not the table its series give: $(tail -1 "$work/$line.err")$(diff "$work/$line.md" "$ROOT/results/$line/TABLE.md" | head -4)"
  fi
done
# And it refuses a line it cannot vouch for: a series without one of the
# others' units, a unit that is not done, and a unit whose call records no
# longer give its levels.
for g in 1 2 3; do /bin/cp -R "$ROOT/results/granite-curve/granite-curve-$g" "$work/gc-$g"; done
gc_units() { python3 -I "$ROOT/scripts/recompute.py" units "$work/gc-1" "$work/gc-2" "$work/gc-3" >/dev/null 2>&1; }
gc_units && ok=1 || ok=0
mv "$work/gc-1/units/granite-4.1-3b-450w-all-cpus" "$work/gc-3b"
gc_units && short=1 || short=0
mv "$work/gc-3b" "$work/gc-1/units/granite-4.1-3b-450w-all-cpus"
rm "$work/gc-2/units/granite-4.0-1b-450w-all-cpus/done"
gc_units && undone=1 || undone=0
: >"$work/gc-2/units/granite-4.0-1b-450w-all-cpus/done"
python3 -I - "$work/gc-1/units/granite-4.1-8b-450w-all-cpus" <<'PY4'
import hashlib, json, os, sys
d = sys.argv[1]; calls = os.path.join(d, "calls.jsonl")
rows = [json.loads(l) for l in open(calls, encoding="utf-8")]
for r in rows:
    if r.get("ok") is True and r.get("level") is not None:
        r["ok"] = False
        break
open(calls, "w", encoding="utf-8").writelines(json.dumps(r) + "\n" for r in rows)
h = hashlib.sha256(open(calls, "rb").read()).hexdigest()
sums = os.path.join(d, "SHA256SUMS")
lines = [(h + "  calls.jsonl") if l.endswith("  calls.jsonl") else l
         for l in open(sums, encoding="utf-8").read().splitlines()]
open(sums, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY4
gc_units && changed=1 || changed=0
rm -rf "$work/gc-1" && /bin/cp -R "$ROOT/results/granite-curve/granite-curve-1" "$work/gc-1"
python3 -I - "$work/gc-1/units/granite-4.1-3b-450w-all-cpus" <<'PY5'
import hashlib, json, os, sys
d = sys.argv[1]; f = os.path.join(d, "manifest.json")
m = json.load(open(f, encoding="utf-8"))
m["unit"]["power_limit_w"] = 350
json.dump(m, open(f, "w", encoding="utf-8"), indent=1, sort_keys=True)
h = hashlib.sha256(open(f, "rb").read()).hexdigest()
sums = os.path.join(d, "SHA256SUMS")
lines = [(h + "  manifest.json") if l.endswith("  manifest.json") else l
         for l in open(sums, encoding="utf-8").read().splitlines()]
open(sums, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY5
gc_units && other=1 || other=0
if [ "$ok$short$undone$changed$other" = 10000 ]; then
  pass "recompute.py units refuses a series short of a unit, a unit not done, calls that no longer give the levels, and a unit measured otherwise in one series"
else
  fail "recompute.py units took a line it cannot vouch for (whole, short, not done, changed calls, other unit: $ok$short$undone$changed$other)"
fi
# The line under that table says how long each machine held a level: equal
# for the published series, and different, in words, when one machine's
# series held theirs for 240 seconds (a copy of m4pro-1 with its capacity
# files and their hashes rewritten so).
/bin/cp -R "$ROOT/results/mac-vs-4090/m4pro-1" "$work/m4pro-long"
python3 -I - "$work/m4pro-long" <<'PY3'
import glob, hashlib, json, os, sys
for f in glob.glob(os.path.join(sys.argv[1], "units", "*", "capacity.json")):
    d = json.load(open(f, encoding="utf-8"))
    d["min_seconds"] = 240.0
    json.dump(d, open(f, "w", encoding="utf-8"), indent=1, sort_keys=True)
    sums = os.path.join(os.path.dirname(f), "SHA256SUMS")
    h = hashlib.sha256(open(f, "rb").read()).hexdigest()
    lines = [(h + "  capacity.json") if l.endswith("  capacity.json") else l
             for l in open(sums, encoding="utf-8").read().splitlines()]
    open(sums, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY3
python3 -I "$ROOT/scripts/recompute.py" compare "$ROOT/results/mac-vs-4090/gpt-oss-20b-1" "$work/m4pro-long" \
  2>/dev/null >"$work/mix.md"
if tail -1 "$work/cmp.md" | grep -q ": 30 s (.*: 30 s (.*equally long\.$" \
   && tail -1 "$work/mix.md" | grep -q "MacBook Pro: 240 s; .*workstation: 30 s\. .*different lengths of time"; then
  pass "the comparison says how long each machine held a level, and says so when the lengths differ"
else
  fail "the comparison's line on how long a level was held is missing, or calls different lengths equal: $(tail -1 "$work/mix.md")"
fi
# Every figure the README gives for line 1 is computed here from TABLE.md,
# and must be in the README as written.
if python3 -I - "$ROOT/results/line1/TABLE.md" "$ROOT/README.md" >"$work/readme.txt" 2>&1 <<'PY2'
import re, sys
rows = []
for line in open(sys.argv[1], encoding="utf-8"):
    m = re.match(r"\| (\S+) \| (\d+) W \| (\S+) \| (\d+) \| ([\d.]+) \(([\d.]+)-([\d.]+)\) \| [\d.]+ s \| (\d+) of (\d+) \|", line)
    if m:
        rows.append({"model": m[1], "w": int(m[2]), "cpus": m[3], "c": int(m[4]), "med": float(m[5]),
                     "lo": float(m[6]), "hi": float(m[7]), "failed": int(m[8]), "calls": int(m[9])})
def cell(model, w, cpus, c):
    return next(r for r in rows if (r["model"], r["w"], r["cpus"], r["c"]) == (model, w, cpus, c))
def pct(a, b):
    return "%.1f%%" % (abs(a / b - 1) * 100)
def most(model, f):
    return max(f(r) for r in rows if r["model"] == model and f(r) is not None)
def other(r, **k):
    try:
        return cell(r["model"], k.get("w", r["w"]), k.get("cpus", r["cpus"]), r["c"])
    except StopIteration:
        return None
b8, b1 = "granite-4.1-8b", "granite-4.0-1b"
a, z = cell(b8, 450, "all", 8), cell(b8, 350, "all", 8)
power = lambda r: abs(r["med"] / other(r, w=450)["med"] - 1) * 100 if r["w"] == 350 else None
cpus = lambda r: abs(r["med"] / other(r, cpus="all")["med"] - 1) * 100 if r["cpus"] != "all" else None
spread = lambda r: (r["hi"] / r["lo"] - 1) * 100
said = {
    "every call": "None of the {:,} calls failed".format(sum(r["calls"] for r in rows)) if not sum(r["failed"] for r in rows) else "a failed call",
    "8B at 450 W, c=8": "%.1f (%.1f-%.1f) calls a minute at 450 W" % (a["med"], a["lo"], a["hi"]),
    "8B at 350 W, c=8": "%.1f (%.1f-%.1f) at 350 W" % (z["med"], z["lo"], z["hi"]),
    "8B power, c=8": "costs %s there" % pct(z["med"], a["med"]),
    "8B power, any c": "at most %.1f%% at any concurrency" % most(b8, power),
    "8B CPUs": "stay within %.1f%%" % most(b8, cpus),
    "8B spread": "inside the %.1f%% its series spread" % most(b8, spread),
    "1B spread": "spread up to %.1f%% apart" % most(b1, spread),
    "1B differences": "up to %.1f%%, cannot" % max(most(b1, power), most(b1, cpus)),
}
readme = open(sys.argv[2], encoding="utf-8").read()
missing = [k + ": " + v for k, v in said.items() if v not in readme]
print("; ".join(missing) if missing else "%d figures" % len(said))
sys.exit(1 if missing else 0)
PY2
then
  pass "every figure the README gives for line 1 is the one TABLE.md gives: $(cat "$work/readme.txt")"
else
  fail "the README's line 1 figures are not the table's: $(cat "$work/readme.txt")"
fi
cp -R "$ROOT/results/line1" "$work/set-extra"
u="$(find "$work/set-extra/line1-3/units" -mindepth 1 -maxdepth 1 -type d | sort | head -1)"
printf 'x\n' >"$u/extra.txt"
if python3 -I "$ROOT/scripts/recompute.py" set "$work/set-extra" >/dev/null 2>"$work/set-extra.err"; then
  fail "a unit with a file its SHA256SUMS does not list went into the table"
else
  pass "a unit with a file its SHA256SUMS does not list stops the table: $(tail -1 "$work/set-extra.err")"
fi
cp -R "$ROOT/results/line1" "$work/set-changed"
u="$(find "$work/set-changed/line1-4/units" -mindepth 1 -maxdepth 1 -type d | sort | head -1)"
printf 'x\n' >>"$u/server.log"  # a file the recomputation does not read: only its hash holds it
if python3 -I "$ROOT/scripts/recompute.py" set "$work/set-changed" >/dev/null 2>"$work/set-changed.err"; then
  fail "a unit changed after it was hashed went into the table"
else
  pass "a unit changed after it was hashed stops the table: $(tail -1 "$work/set-changed.err")"
fi
# Machines side by side (recompute.py compare): a station unit, a Mac unit
# with the battery read, a Mac unit without it, a Mac unit with one reading
# in its window, and a station unit with part of the model on the CPU, made
# here with every number known. The power is the median of the readings taken
# inside the top concurrency's window only, three at least; a Mac's draw is its
# input less the battery's power; the prompt rate leaves out cached prompts;
# no energy per token follows from a board power that leaves the CPU out.
if python3 -I - "$ROOT/scripts/recompute.py" "$work/cmp" <<'PY'
import contextlib, hashlib, importlib.util, io, json, os, sys
spec = importlib.util.spec_from_file_location("recompute", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
base = sys.argv[2]
T0 = 1796230000.0  # 2026-12-02T15:46:40Z

def unit(series, uid, accel, model, kind, args=(), battery=True, cadence="fast"):
    d = os.path.join(base, series, "units", uid)
    os.makedirs(d)
    recs = [{"type": "start", "levels": [1, 8], "min_seconds": 0, "requests": 1}]
    t = T0
    for c, n, comp in ((1, 4, 10), (8, 8, 20)):
        for i in range(n):
            recs.append({"type": "call", "level": c, "ok": True, "s": 2.0, "start_unix": t + i,
                         "completion": comp, "prompt": 300, "i": i, "seed": 0, "error": None})
        recs.append({"type": "level", "concurrency": c, "calls": n, "wall_s": 10.0, "min_seconds": 0})
        t += 100
    recs.append({"type": "end"})
    with open(os.path.join(d, "calls.jsonl"), "w") as f:
        f.write("".join(json.dumps(r) + "\n" for r in recs))
    lv = [m.aggregate(c, w, done) for c, w, done in m.levels_from(os.path.join(d, "calls.jsonl"))]
    json.dump({"levels": lv, "server": {"ACCELERATOR": accel, "MODEL": model, "SLOTS": "8", "THREADS": "0"}},
              open(os.path.join(d, "capacity.json"), "w"))
    json.dump({"unit": {"id": uid, "model": model}, "server_args": list(args)}, open(os.path.join(d, "manifest.json"), "w"))
    with open(os.path.join(d, "server.log"), "w") as f:
        f.write("slot print_timing: prompt eval time =     500.00 ms /   300 tokens (x)\n"
                "slot print_timing: prompt eval time =     250.00 ms /   300 tokens (x)\n"
                "slot print_timing: prompt eval time =      10.00 ms /     1 tokens (x)\n")
    # Samples every second from T0-5 to T0+120: power 100 W outside the top
    # level's window (T0+100 .. T0+109), 300 W inside it.
    with open(os.path.join(d, "gpu-samples.csv"), "w") as f:
        if kind == "station":
            import time as tm
            f.write("timestamp, power.draw [W], utilization.gpu [%], memory.used [MiB]\n")
            for s in range(-5, 121):
                w = 300.0 if 100 <= s <= 109 else 100.0
                f.write("%s.000, %.2f, 50, %d\n" % (tm.strftime("%Y/%m/%d %H:%M:%S", tm.gmtime(T0 + s)), w, 1000 + s))
        else:
            import time as tm
            f.write("t,system_power_in_mw,gpu_utilization_pct,gpu_memory_in_use_bytes,server_rss_kib,load_1m"
                    + (",battery_pct,battery_instant_ma,battery_power_mw\n" if battery else "\n"))
            # A Mac's readings change only now and then, as its own do once a
            # minute: 18 W until 50 s, 20 W from the level before the window,
            # then inside the window (100 .. 109) four fresh readings of 63,
            # 62, 64 and 63 W ("fast"), or one of 63 W held throughout ("slow",
            # as a 30-second level reads a Mac).
            fast = {100: 63000, 103: 62000, 106: 64000, 109: 63000}
            held = 18000
            for s in range(-5, 121):
                inside = 100 <= s <= 109
                if s == 50 or s == 110:
                    held = 20000
                elif inside and (cadence == "slow" and s == 100 or cadence == "fast" and s in fast):
                    held = 63000 if cadence == "slow" else fast[s]
                row = "%s,%d,50,%d,1,1.0" % (tm.strftime("%Y-%m-%dT%H:%M:%SZ", tm.gmtime(T0 + s)),
                                              held, 5000000000 + s)
                if battery:
                    row += ",75,%d,%d" % (-1400 if inside else 0, -17000 if inside else 0)
                f.write(row + "\n")
    names = sorted(os.listdir(d))
    with open(os.path.join(d, "SHA256SUMS"), "w") as f:
        f.write("".join("%s  %s\n" % (hashlib.sha256(open(os.path.join(d, n), "rb").read()).hexdigest(), n) for n in names))
    open(os.path.join(d, "done"), "w").close()
    return d

st = m.unit_figures(unit("st-1", "u", "GPU, station", "m-a", "station"))
mac = m.unit_figures(unit("mac-1", "u", "GPU, Mac", "m-a", "mac"))
old = m.unit_figures(unit("mac-0", "u", "GPU, Mac", "m-a", "mac", battery=False))
slow = m.unit_figures(unit("mac-2", "u", "GPU, Mac", "m-c", "mac", cadence="slow"))
cpu = unit("st-2", "u", "GPU, station", "m-b", "station", args=["-ngl", "99", "--n-cpu-moe", "26"])
out = io.StringIO()
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
    m.compare([os.path.join(base, s) for s in ("st-1", "st-2", "mac-0", "mac-1", "mac-2")])
table = out.getvalue()
ok = (st["power"] == 300.0 and st["one_out"] == 4.0 and st["top_out"] == 16.0 and st["top"] == 8
      and st["prompt"] == 900.0 and st["memory"] == (1000 + 120) * 1048576
      and abs(st["wh_per_m"] - 300.0 / 16.0 * 1e6 / 3600) < 1e-6
      and mac["power"] == 63.0 + 17.0 and mac["input"] == 63.0 and mac["memory"] == 5000000120
      and old["power"] is None and old["wh_per_m"] is None and old["input"] == 63.0
      and slow["power"] is None and slow["input"] is None and slow["wh_per_m"] is None
      and "| GPU, Mac | m-c | mac-2 |" in table and table.count("not shown: fewer than 3 readings inside the window") == 2
      and m.unit_figures(cpu)["wh_per_m"] is None and m.unit_figures(cpu)["power"] == 300.0
      and "not shown: part of the model runs on the CPU" in table
      and "an estimate (1 of 2 series give 3 readings or more of both inside the window" in table
      and "| GPU, station | m-a | st-1 |" in table and "| 5208 |" in table)
if not ok:
    print(st, mac, old, slow, table, file=sys.stderr)
sys.exit(0 if ok else 1)
PY
then
  pass "machines side by side: power from three readings or more taken in the top level's window, a Mac's input plus its battery, no energy per token from a board power that leaves the CPU out"
else
  fail "the comparison takes power outside its window, misreads a Mac's battery or memory, or prints energy it cannot know"
fi
exit "$failed"
