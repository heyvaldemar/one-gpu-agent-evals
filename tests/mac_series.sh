#!/usr/bin/env bash
# mac_series.sh - mac/run_series.py on a plan whose server "release" is an
# archive holding a wrapper around tests/stub_server.py, a library and a link
# to it, so every step of a unit runs with no Mac, no GPU and no model: the
# pinned archive and its unpacked directory, the server's time to ready on
# 127.0.0.1, the flagship's capacity.py through loadgen/calls.py from the
# plan's Python, the recomputation, the manifest, the unit's SHA256SUMS. Then:
#   - the server is given the release's arguments with 127.0.0.1 in place of
#     0.0.0.0 and the model's own path, and the manifest says so;
#   - a unit done before is not run again, and one cut short is set aside and
#     redone;
#   - a release archive that is not the pinned one, and an unpacked directory
#     that is not that archive (a library changed, a link pointing elsewhere,
#     a file added), each stop the series before any unit, unrun;
#   - a server that exits ends its unit at once, with its exit code;
#   - a Mac that is not quiet (its load, its GPU busy with no server, a
#     virtual machine beside it) stops a unit, after a wait for it to settle;
#   - the names check before the push fails closed, and a manifest names
#     only allowlisted processes;
#   - the private check skips a llama.cpp log's leading time, and only that;
#   - outside the test, a machine that is not a Mac with Apple silicon is
#     refused.
# The Mac's own checks (power source, Low Power Mode, load) are skipped and
# recorded as skipped (MAC_SERIES_TEST): a Linux runner has none of them.
# tests/mac-series-plants.tsv breaks the runner in turn; this test must notice.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FLAGSHIP="${FLAGSHIP:-$("$ROOT/scripts/sources.sh" path flagship)}"
ARCHIVE="$(dirname "$FLAGSHIP")/release/kubernetes-air-gapped-ai-agent-v1.9.0.tar.gz"
SHA="$(awk '$1 == "flagship" {print $4}' "$ROOT/sources.lock")"
mkdir -p "$ROOT/.cache"
work="$(mktemp -d "$ROOT/.cache/mac-series-test.XXXXXX")"
bin="$work/src/stub-rel"
mkdir -p "$work/models" "$bin" "$work/rel"
trap '/bin/rm -rf "$work"' EXIT
failed=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failed=1; }
PY="$(command -v python3)"
PYV="$("$PY" -I -c 'import sys; print("%d.%d" % sys.version_info[:2])')"

head -c 4096 /dev/urandom >"$work/models/stub-model.gguf"
sum() { python3 -I -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$1"; }
printf 'stub-model https://huggingface.co/example/stub/resolve/%040d/stub.gguf %s Apache-2.0 unpinned\n' 0 "$(sum "$work/models/stub-model.gguf")" >"$work/models.lock"
# The stub stands in for llama-server: it answers --version, records the
# arguments it was given, and serves on the port they name.
cat >"$bin/llama-server" <<EOF
#!/bin/sh
[ "\$1" = "--version" ] && { echo "version: 0 (stub)"; exit 0; }
printf '%s\n' "\$@" >"$work/args.txt"
port=8080; prev=""
for a in "\$@"; do [ "\$prev" = "--port" ] && port="\$a"; prev="\$a"; done
exec "$PY" -I "$ROOT/tests/stub_server.py" "\$port" 127.0.0.1
EOF
cat >"$bin/llama-server-exits" <<'EOF'
#!/bin/sh
[ "$1" = "--version" ] && { echo stub; exit 0; }
sleep 1; exit 3
EOF
chmod +x "$bin/llama-server" "$bin/llama-server-exits"
head -c 512 /dev/urandom >"$bin/libstub.0.1.dylib"
ln -s libstub.0.1.dylib "$bin/libstub.dylib"
COPYFILE_DISABLE=1 tar -czf "$work/rel.tar.gz" -C "$work/src" stub-rel
tar -xzf "$work/rel.tar.gz" -C "$work/rel"

python3 -I - "$work" "$FLAGSHIP" "$ARCHIVE" "$SHA" "$PY" "$PYV" "$(sum "$work/rel.tar.gz")" <<'PY'
import json, sys
work, flagship, archive, sha, py, pyv, rsum = sys.argv[1:]
d = work + "/rel/stub-rel"
plan = {
    "series": "test", "accelerator": "stub, tests/mac_series.sh",
    "flagship": {"tag": "v1.9.0", "sha256": sha, "archive": archive, "dir": flagship},
    "models_dir": work + "/models",
    "server": {"archive": work + "/rel.tar.gz", "archive_sha256": rsum, "dir": d, "binary": d + "/llama-server",
               "ready_timeout_s": 60, "build": {"tag": "stub", "url": "stub"},
               "args": ["-m", "/models/model.gguf", "--alias", "@MODEL@", "-np", "8", "--host", "0.0.0.0", "--port", "18080"]},
    "client": {"python": py, "python_version": pyv},
    "quiet": {"max_load_1m": 1000},
    "units": [{"id": "u1", "model": "stub-model", "levels": [1, 2], "min_seconds": 0},
              {"id": "u2", "model": "stub-model", "levels": [1], "min_seconds": 0}],
}
json.dump(plan, open(work + "/plan.json", "w"), indent=1)
json.dump(dict(plan, server=dict(plan["server"], archive_sha256="f" * 64)), open(work + "/plan-badbin.json", "w"), indent=1)
json.dump(dict(plan, server=dict(plan["server"], dir=work + "/damaged/stub-rel",
                                 binary=work + "/damaged/stub-rel/llama-server")), open(work + "/plan-damaged.json", "w"), indent=1)
json.dump(dict(plan, server=dict(plan["server"], binary=d + "/llama-server-exits")), open(work + "/plan-exits.json", "w"), indent=1)
PY

series() { MAC_SERIES_TEST="a Linux runner is not a Mac" MODELS_LOCK="$work/models.lock" python3 -I "$ROOT/mac/run_series.py" "$@"; }
last() { python3 -I -c 'import json, sys; s = json.load(open(sys.argv[1])); print(json.dumps(s["invocations"][-1]))' "$1/series.json"; }

# A whole series.
if series "$work/plan.json" "$work/out" >"$work/run1.txt" 2>&1; then
  pass "a whole series ran: $(grep -c '^PASS' "$work/run1.txt") units done"
else
  fail "the series did not finish: $(tail -3 "$work/run1.txt" | tr '\n' ' ')"
fi
for u in u1 u2; do
  d="$work/out/units/$u"
  if [ -f "$d/done" ] && (cd "$d" && sha256sum -c --quiet SHA256SUMS) && [ -s "$d/calls.jsonl" ] && grep -q '^PASS' "$d/recompute.txt"; then
    pass "unit $u: done, its SHA256SUMS hold, its levels recomputed from its calls"
  else
    fail "unit $u is not a done unit with its sums, calls and recomputation"
  fi
done
if python3 -I - "$work" <<'PY'
import json, sys
work = sys.argv[1]
m = json.load(open(work + "/out/units/u1/manifest.json"))
a = m["server_args"]
given = open(work + "/args.txt").read().split()
ok = (a[a.index("--host") + 1] == "127.0.0.1" and "0.0.0.0" not in a and a == given
      and a[a.index("-m") + 1] == work + "/models/stub-model.gguf" and a[a.index("--alias") + 1] == "stub-model"
      and "127.0.0.1" in m["host"] and "readings_given" in m and m["server_exit"] is not None
      and "input_is_machine_draw" in m["battery"])
s = json.load(open(work + "/out/series.json"))
ok = ok and s["invocations"][0]["preflight"]["test"] and s["invocations"][0]["preflight"]["server"]["version"]
sys.exit(0 if ok else 1)
PY
then
  pass "the server got the release's arguments on 127.0.0.1 with the model's path, and the manifest says so"
else
  fail "the server's arguments or the manifest are not what the plan and ADR 5 say"
fi

# Run again: nothing to do. Then a unit cut short is set aside and redone.
series "$work/plan.json" "$work/out" >"$work/run2.txt" 2>&1
if [ "$(last "$work/out" | python3 -I -c 'import json, sys; print(sorted(set(json.load(sys.stdin)["units"].values())))')" = "['done before']" ]; then
  pass "a series run again measures no done unit again"
else
  fail "a done unit was measured again: $(tail -2 "$work/run2.txt" | tr '\n' ' ')"
fi
mv "$work/out/units/u2" "$work/out/units/u2.partial" && /bin/rm -f "$work/out/units/u2.partial/done"
series "$work/plan.json" "$work/out" >"$work/run3.txt" 2>&1
if [ -f "$work/out/units/u2/done" ] && ls -d "$work"/out/units/u2.interrupted-* >/dev/null 2>&1 \
   && last "$work/out" | grep -q '"interrupted_units": \["u2"\]'; then
  pass "a unit cut short is set aside under a name of its own and measured again"
else
  fail "a unit cut short was not set aside and redone: $(tail -2 "$work/run3.txt" | tr '\n' ' ')"
fi

# A release archive that is not the pinned one is refused, and nothing in it run.
/bin/rm -f "$work/args.txt"
if series "$work/plan-badbin.json" "$work/out-badbin" >"$work/run-badbin.txt" 2>&1; then
  fail "a server release archive that is not the pinned one ran"
elif grep -q "release archive is" "$work/run-badbin.txt" && [ -z "$(ls "$work/out-badbin/units")" ] && [ ! -e "$work/args.txt" ] \
     && python3 -I -c 'import json, sys; sys.exit("version" in json.load(open(sys.argv[1]))["invocations"][0]["preflight"]["server"])' "$work/out-badbin/series.json"; then
  pass "a server release archive that is not the pinned one stops the series before any unit, unrun"
else
  fail "an archive that is not the pinned one was not refused cleanly: $(tail -2 "$work/run-badbin.txt" | tr '\n' ' ')"
fi
# An unpacked directory that is not its archive is refused, unrun: a library
# changed, a link pointing elsewhere, a file the archive does not hold.
for damage in changed relinked added; do
  /bin/rm -rf "$work/damaged" "$work/out-$damage" "$work/args.txt"
  mkdir -p "$work/damaged" && tar -xzf "$work/rel.tar.gz" -C "$work/damaged"
  case "$damage" in
    changed) printf x >>"$work/damaged/stub-rel/libstub.0.1.dylib" ;;
    relinked) /bin/rm -f "$work/damaged/stub-rel/libstub.dylib"; ln -s llama-server "$work/damaged/stub-rel/libstub.dylib" ;;
    added) printf x >"$work/damaged/stub-rel/libggml-extra.dylib" ;;
  esac
  if series "$work/plan-damaged.json" "$work/out-$damage" >"$work/run-$damage.txt" 2>&1; then
    fail "a release directory with a library $damage ran"
  elif grep -q "is not its release archive unpacked" "$work/run-$damage.txt" && [ -z "$(ls "$work/out-$damage/units")" ] && [ ! -e "$work/args.txt" ]; then
    pass "a release directory with a library $damage stops the series before any unit, unrun"
  else
    fail "a release directory with a library $damage was not refused cleanly: $(tail -2 "$work/run-$damage.txt" | tr '\n' ' ')"
  fi
done

# A server that exits ends its unit at once.
t0=$(date +%s)
series "$work/plan-exits.json" "$work/out-exits" >"$work/run-exits.txt" 2>&1
t1=$(date +%s)
if grep -q "exited with code 3" "$work/run-exits.txt" && [ $((t1 - t0)) -lt 30 ] && ls -d "$work"/out-exits/units/u1.failed-* >/dev/null 2>&1; then
  pass "a server that exits ends its unit at once with its exit code ($((t1 - t0)) s)"
else
  fail "a server that exited was waited for or not named: $((t1 - t0)) s, $(tail -2 "$work/run-exits.txt" | tr '\n' ' ')"
fi

# The Mac is quiet only when its load, its idle GPU and the absence of a
# virtual machine all say so; each alone stops a unit.
if python3 -I - "$ROOT/mac/run_series.py" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("mac_runner", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
plan = {"quiet": {"max_load_1m": 3, "max_gpu_idle_pct": 10}}
calm = [(1.0, "WindowServer"), (0.5, "Finder")]
cases = [
    (m.quiet_refusal(plan, 1.5, 2, calm), None),
    (m.quiet_refusal(plan, 4.2, 2, calm), "load"),
    (m.quiet_refusal(plan, 1.5, 55, calm), "GPU is busy"),
    (m.quiet_refusal(plan, 1.5, None, calm), "GPU is busy"),
    (m.quiet_refusal(plan, 1.5, 2, calm + [(3.0, "com.apple.Virtualization.VirtualMachine")]), "virtual machine"),
    (m.quiet_refusal(plan, 1.5, 2, calm + [(0.1, "limactl")]), "virtual machine"),
]
bad = [i for i, (got, want) in enumerate(cases) if (want is None) != (got is None) or (want and want not in got)]
sys.exit(1 if bad else 0)
PY
then
  pass "a quiet Mac passes, and a high load, a busy idle GPU or a virtual machine each stops a unit"
else
  fail "the quiet check let a busy Mac through, or stopped a quiet one"
fi

# The names check fails closed: a long host name in any case and inside
# another word, a short one as a word, the user's name as a word or in a
# path, all stop the push; words that merely contain the user's name or a
# short host name do not, and neither does a generic word like mac that a
# network may hand out as the host name.
nc() { mkdir -p "$work/nc" && printf '%s\n' "$1" >"$work/nc/f.txt" && "$ROOT/mac/names_check.sh" "$work/nc" qa lab-node-7 "Test Laptop" ook MAC >/dev/null; }
ok=1
nc "loaded on LAB-NODE-7.local" && ok=0
nc "mounted from xlab-node-7y" && ok=0
nc "served by OOK.local" && ok=0
nc "an Apple M4 Pro in a MacBook Pro" || ok=0
nc '"mac": {"input_w": 61.2}' || ok=0
nc "built by test laptop at noon" && ok=0
nc "model at /Users/QA/models" && ok=0
nc "fuse 3 qa" && ok=0
nc "author qa@example.org" && ok=0
nc "Qatari aquaqa and equal" || ok=0
nc "nothing here" || ok=0
/bin/rm -rf "$work/nc"
if [ "$ok" = 1 ]; then
  pass "the names check stops the push on a host or user name in any form, and not on a word that only contains a user or short host name, or on a generic host name like mac"
else
  fail "the names check let a name through, or stopped a clean file"
fi
# A Mac that is only not quiet yet is waited for, up to the plan's limit; any
# other refusal is returned at once.
if python3 -I - "$ROOT/mac/run_series.py" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("mac_runner", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
def seq(*answers):
    it = iter(answers)
    return lambda: ({}, next(it))
slept = []
settles = m.wait_quiet(seq("the Mac is not quiet: load 4", "the GPU is busy with no server running", None), 600, 15, slept.append)
never = m.wait_quiet(seq(*(["the Mac is not quiet: load 4"] * 100)), 60, 15, lambda s: None)
battery = m.wait_quiet(seq("the Mac is not on mains power (battery)", None), 600, 15, lambda s: None)
ok = (settles == (({}, None), 30) and slept == [15, 15] and never[1] == 60 and "not quiet" in never[0][1]
      and battery == (({}, "the Mac is not on mains power (battery)"), 0))
sys.exit(0 if ok else 1)
PY
then
  pass "a Mac still settling after a unit is waited for up to the limit, and a battery is refused at once"
else
  fail "the wait for a quiet Mac does not wait, waits forever, or waits on a refusal it should not"
fi
# The battery is read from the same output as the input power: its charge,
# never the raw capacity in mAh beside it, and its current below zero as
# below zero, and nothing else wrapped round (a GPU's utilization stays as
# printed, never an idle one). A unit whose battery gave or took power, by its current or its
# charge, says its input is not the machine's draw, and one whose current
# was not read does not say it is.
if python3 -I - "$ROOT/mac/run_series.py" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("mac_runner", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
text = ('  "AppleRawCurrentCapacity" = 6509\n  "CurrentCapacity" = 77\n'
        '  "InstantAmperage" = 18446744073709550616\n'
        '  "PowerTelemetryData" = {"SystemPowerIn"=62500,"BatteryPower"=5000}\n')
r = m.readings(lambda cmd: text if "AppleSmartBattery" in cmd else '"Device Utilization %"=18446744073709551615')
steady = m.battery_summary([(77, 0), (77, 0), (77, 0)])
fell = m.battery_summary([(77, 0), (76, 0), (76, 0)])
gave = m.battery_summary([(77, 0), (77, -1000), (77, 0)])
rose = m.battery_summary([(77, 0), (78, 0)])
took = m.battery_summary([(77, 0), (77, 500)])
dipped = m.battery_summary([(77, 0), (76, 0), (77, 0)])
none = m.battery_summary([(None, None)])
no_current = m.battery_summary([(77, None), (77, None)])
ok = (r["battery_pct"] == 77 and r["battery_instant_ma"] == -1000 and r["battery_power_mw"] == 5000
      and r["system_power_in_mw"] == 62500 and r["gpu_utilization_pct"] == 18446744073709551615
      and steady == {"pct_start": 77, "pct_end": 77, "min_instant_ma": 0, "max_instant_ma": 0,
                     "battery_gave": False, "battery_took": False, "input_is_machine_draw": True}
      and (fell["battery_gave"], fell["battery_took"], fell["input_is_machine_draw"]) == (True, False, False)
      and (gave["battery_gave"], gave["battery_took"], gave["min_instant_ma"]) == (True, False, -1000)
      and (rose["battery_gave"], rose["battery_took"], rose["input_is_machine_draw"]) == (False, True, False)
      and (took["battery_took"], took["max_instant_ma"], took["input_is_machine_draw"]) == (True, 500, False)
      and (dipped["battery_gave"], dipped["battery_took"]) == (True, True)
      and none["input_is_machine_draw"] is None and no_current["input_is_machine_draw"] is None)
sys.exit(0 if ok else 1)
PY
then
  pass "the battery's charge and current are read as they are, and a unit whose battery gave or took power says so"
else
  fail "the battery is misread, or a unit whose battery gave or took power does not say so"
fi

# A series' start waits for a Mac still settling, like a unit does: its GPU
# still drawing a page just closed is not a refusal (3 December).
if python3 -I - "$ROOT/mac/run_series.py" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("mac_runner", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
def seq(*answers):
    it = iter(answers)
    return lambda plan, test: ({}, next(it))
m.time.sleep = lambda s: None
plan = {"quiet": {"max_wait_s": 600},
        "server": {"binary": "/nonexistent/llama-server", "archive": "/nonexistent.zip", "archive_sha256": "0" * 64}}
m.mac_state = seq("the GPU is busy with no server running: 26% in use", "the Mac is not quiet: load 4", None)
pre, why = m.preflight(plan, None)
settled = pre["mac"]["waited_s"] == 30 and "release archive" in why
m.mac_state = seq(*(["the GPU is busy with no server running: 26% in use"] * 100))
pre, why = m.preflight(plan, None)
never = pre["mac"]["waited_s"] == 600 and "GPU is busy" in why
sys.exit(0 if settled and never else 1)
PY
then
  pass "a series' start waits for a Mac still settling, up to the plan's limit"
else
  fail "a series' start refuses a Mac still settling, or waits past the limit"
fi

# Only allowlisted process names reach a manifest.
if python3 -I - "$ROOT/mac/run_series.py" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("mac_runner", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
sys.exit(0 if m.busiest([(50.0, "PersonalApp"), (10.0, "WindowServer")]) == ["other 50%", "WindowServer 10%"] else 1)
PY
then
  pass "a manifest names only allowlisted processes, any other as other"
else
  fail "a process name outside the allowlist reached the manifest"
fi

# A llama.cpp server log past ten minutes starts its lines with a time that
# reads like an address (minutes.seconds.ms.us): the private check skips that
# prefix in a .log file and still reads the rest of the line, and every other
# file whole. The times are built with printf, so this file holds no address.
pc="$work/private"
mkdir -p "$pc/ok" "$pc/after" "$pc/md" "$pc/mid"
lt() { printf '%d.%02d.%03d.%03d' "$@"; }
{ printf '%s I slot print_timing: id 0\n' "$(lt 10 15 123 200)"
  printf '%s W srv  log past 172 minutes\n' "$(lt 172 16 200 100)"; } >"$pc/ok/server.log"
printf '%s I srv  listening on %s\n' "$(lt 10 15 123 200)" "$(printf '%d.%d.%d.%d' 10 77 0 1)" >"$pc/after/server.log"
printf '%s I srv  a note, not a log\n' "$(lt 10 15 123 200)" >"$pc/md/notes.md"
printf 'at %s I srv  not at the start\n' "$(lt 10 15 123 200)" >"$pc/mid/server.log"
if python3 -I "$ROOT/scripts/private_check.py" "$pc/ok" >"$pc/ok.txt" 2>&1; then
  pass "a llama.cpp log past ten and 172 minutes passes the private check"
else
  fail "a llama.cpp log time was read as a private address: $(head -2 "$pc/ok.txt" | tr '\n' ' ')"
fi
for case in after md mid; do
  if python3 -I "$ROOT/scripts/private_check.py" "$pc/$case" >"$pc/$case.txt" 2>&1; then
    fail "the private check skipped more than a log's leading time ($case)"
  elif grep -q "an address in a private range" "$pc/$case.txt"; then
    pass "a private address is still found beside the log-time skip ($case)"
  else
    fail "the private check failed for another reason ($case): $(head -2 "$pc/$case.txt" | tr '\n' ' ')"
  fi
done

# Outside the test, a machine that is not a Mac with Apple silicon is refused.
if [ "$(uname -s)" != Darwin ]; then
  if MODELS_LOCK="$work/models.lock" python3 -I "$ROOT/mac/run_series.py" "$work/plan.json" "$work/out-linux" >"$work/run-linux.txt" 2>&1; then
    fail "the Mac runner ran on $(uname -s)"
  elif grep -q "a Mac with Apple silicon" "$work/run-linux.txt" && [ -z "$(ls "$work/out-linux/units")" ]; then
    pass "outside the test, a machine that is not a Mac is refused before any unit"
  else
    fail "a machine that is not a Mac was not refused cleanly: $(tail -2 "$work/run-linux.txt" | tr '\n' ' ')"
  fi
fi

exit "$failed"
