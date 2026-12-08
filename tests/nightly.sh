#!/usr/bin/env bash
# tests/nightly.sh - the Mac's series by night (mac/nightly.sh, mac/nightly.py
# and the LaunchAgent that starts it), with no Mac: a made-up bench, a stub in
# place of series-job.sh and a bare repository in place of the results'
# remote. It must hold that:
#   - the queue is mac/plans in the order of its numbers; a plan is done when
#     every unit has its done marker in the results clone, and one begun and
#     not finished is the one run again;
#   - a plan's not_before keeps it waiting until that UTC date, and a plan
#     that cannot be run as it is (a series not its file's name, a date that
#     is not one) is named, never run;
#   - outside the night's hours nothing runs and nothing is pushed;
#   - inside them one series runs, then status/nightly.json is pushed under
#     the runner's author, in UTC, with what the night did;
#   - a night already running, or a series already running, stops a second;
#   - the job never moves the bench's repository;
#   - the LaunchAgent starts it inside the night's hours, at its normal
#     priority, not at load, and from /Users/Shared/bench.
# tests/nightly-plants.tsv breaks these in turn; this test must notice.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap '/bin/rm -rf "$work"' EXIT
failed=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failed=1; }

# The queue, on made-up plans and results.
if python3 -I - "$ROOT/mac/nightly.py" "$work/q" <<'PY'
import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("nightly", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
base = sys.argv[2]
plans, series = os.path.join(base, "plans"), os.path.join(base, "series")
os.makedirs(plans); os.makedirs(series)
def plan(n, **kw):
    p = {"series": "m4pro-%d" % n, "units": [{"id": "a"}, {"id": "b"}]}
    p.update(kw)
    json.dump(p, open(os.path.join(plans, "m4pro-%d.json" % n), "w"))
def finish(n, units=("a", "b")):
    for u in units:
        d = os.path.join(series, "m4pro-%d" % n, "units", u)
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "done"), "w").close()
ok = []
for n in (1, 2, 9, 10):
    plan(n)
open(os.path.join(plans, "notes.json"), "w").write("{}")
ok.append(m.queue(plans) == ["m4pro-1", "m4pro-2", "m4pro-9", "m4pro-10"])
ok.append(m.pick(plans, series, "2026-12-07") == ["run", "m4pro-1", "3"])
finish(1)
finish(2, units=("a",))
ok.append(m.pick(plans, series, "2026-12-07") == ["run", "m4pro-2", "2"])
finish(2)
plan(9, not_before="2026-12-14")
ok.append(m.pick(plans, series, "2026-12-13") == ["wait", "m4pro-9", "2026-12-14"])
ok.append(m.pick(plans, series, "2026-12-14") == ["run", "m4pro-9", "1"])
finish(9); finish(10)
ok.append(m.pick(plans, series, "2026-12-14") == ["empty"])
plan(11, series="m4pro-12")
ok.append(m.pick(plans, series, "2026-12-14")[:2] == ["bad", "m4pro-11"])
plan(11, not_before="14.12.2026")
ok.append(m.pick(plans, series, "2026-12-14")[:2] == ["bad", "m4pro-11"])
plan(11, not_before="2026-02-30")
ok.append(m.pick(plans, series, "2026-12-14")[:2] == ["bad", "m4pro-11"])
plan(11, units=[])
ok.append(m.pick(plans, series, "2026-12-14") == ["run", "m4pro-11", "0"])
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  pass "the queue: plans by number, done when every unit is, a begun one run again, not_before kept, a bad plan named"
else
  fail "the queue picks the wrong plan, runs one before its date, or runs one that cannot be run as it is"
fi

# A made-up bench: the job's own files, made-up plans, a results clone whose
# remote is a bare repository, and a stub series-job.sh that records its call.
bench="$work/bench"
mkdir -p "$bench/repo/mac/plans" "$bench/repo/scripts" "$bench/stub"
cp "$ROOT/mac/nightly.sh" "$ROOT/mac/nightly.py" "$ROOT/mac/names_check.sh" "$bench/repo/mac/"
cp "$ROOT/scripts/private_check.py" "$bench/repo/scripts/"
printf '{"series": "m4pro-1", "units": [{"id": "a"}]}\n' >"$bench/repo/mac/plans/m4pro-1.json"
printf '{"series": "m4pro-2", "not_before": "2999-01-01", "units": [{"id": "a"}]}\n' >"$bench/repo/mac/plans/m4pro-2.json"
git -C "$bench/repo" init -q && git -C "$bench/repo" add -A \
  && git -C "$bench/repo" -c user.name=t -c user.email=t@t.invalid commit -q -m plans
git init -q --bare "$work/remote.git"
git clone -q "$work/remote.git" "$bench/results" 2>/dev/null
git -C "$bench/results" -c user.name=t -c user.email=t@t.invalid commit -q --allow-empty -m start
git -C "$bench/results" push -q origin HEAD 2>/dev/null
cat >"$bench/stub/series-job.sh" <<EOF
#!/bin/bash
echo "\$1" >>"$work/calls"
mkdir -p "$bench/results/series/\$1/units/a" && touch "$bench/results/series/\$1/units/a/done"
exit 0
EOF
chmod +x "$bench/stub/series-job.sh"
head0="$(git -C "$bench/repo" rev-parse HEAD)"
# Run in a zone eight hours off UTC, so a time written by the zone shows.
night() { TZ=Etc/GMT+8 BENCH="$bench" PY=python3 SERIES_JOB="$bench/stub/series-job.sh" NIGHTLY_HOUR="$1" bash "$bench/repo/mac/nightly.sh"; }
pushed() { git -C "$work/remote.git" show HEAD:status/nightly.json 2>/dev/null; }

night 14; rc=$?
if [ "$rc" = 0 ] && [ ! -e "$work/calls" ] && [ -z "$(pushed)" ]; then
  pass "outside the night's hours: no series, nothing pushed"
else
  fail "the job ran or pushed outside the night's hours (exit $rc)"
fi
night 23 >/dev/null; night 0 >/dev/null; night 5 >/dev/null
if [ ! -e "$work/calls" ]; then
  pass "the night's hours are 01 to 04: neither 23, 00 nor 05 starts it"
else
  fail "the job started outside 01 to 04"
fi

mkdir "$bench/state" 2>/dev/null; mkdir "$bench/state/nightly.lock"
night 2
if [ ! -e "$work/calls" ]; then pass "a night still running stops a second one"; else fail "two nights ran at once"; fi
rmdir "$bench/state/nightly.lock"

# A process whose command line names the runner, as a series started by hand.
bash -c 'exec -a "python3 -I mac/run_series.py" sleep 30' &
busy=$!
sleep 1
night 2
kill "$busy" 2>/dev/null; wait "$busy" 2>/dev/null
if [ ! -e "$work/calls" ]; then pass "a series already running stops the night's"; else fail "the night started a series beside one already running"; fi

night 2; rc=$?
st="$(pushed)"
author="$(git -C "$work/remote.git" log -1 --format='%an <%ae>' 2>/dev/null)"
if [ "$rc" = 0 ] && [ "$(cat "$work/calls" 2>/dev/null)" = "m4pro-1" ] && [ ! -e "$bench/state/nightly.lock" ] \
   && python3 -I -c 'import calendar,json,sys,re,time; d=json.loads(sys.argv[1]); sys.exit(0 if d["action"]=="run" and d["plan"]=="m4pro-1" and d["series_job_exit"]=="0" and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", d["at"]) and abs(calendar.timegm(time.strptime(d["at"], "%Y-%m-%dT%H:%M:%SZ")) - time.time()) < 600 else 1)' "$st" \
   && [ "$author" = "m4pro-runner <m4pro-runner@users.noreply.invalid>" ]; then
  pass "a night runs the one plan due, then pushes its status in UTC under the runner's author"
else
  fail "the night did not run the plan due once, or its status, its time or its author is wrong (exit $rc)"
fi

night 3
st="$(pushed)"
if [ "$(wc -l <"$work/calls" | tr -d ' ')" = 1 ] \
   && python3 -I -c 'import json,sys; d=json.loads(sys.argv[1]); sys.exit(0 if d["action"]=="wait" and d["plan"]=="m4pro-2" and d["detail"]=="2999-01-01" else 1)' "$st"; then
  pass "a plan not yet due waits, and the status says until when"
else
  fail "a plan ran before its not_before, or the status does not say it waits"
fi

if [ "$(git -C "$bench/repo" rev-parse HEAD)" = "$head0" ] && [ -z "$(git -C "$bench/repo" status --porcelain)" ] \
   && ! grep -Eq 'git[^|;&]*(pull|fetch|reset|checkout|merge|rebase|switch|clean)' "$ROOT/mac/nightly.sh"; then
  pass "the bench's repository stays at its commit: the job never moves it"
else
  fail "the job moves or changes the bench's repository"
fi

if python3 -I - "$ROOT/mac/launchd/local.one-gpu-agent-evals.nightly.plist" "$ROOT/mac/nightly.sh" <<'PY'
import plistlib, re, sys
p = plistlib.load(open(sys.argv[1], "rb"))
sh = open(sys.argv[2]).read()
first = int(re.search(r'NIGHT_FIRST="\$\{NIGHT_FIRST:-([0-9]+)\}"', sh).group(1))
last = int(re.search(r'NIGHT_LAST="\$\{NIGHT_LAST:-([0-9]+)\}"', sh).group(1))
when = p.get("StartCalendarInterval", {})
ok = (p.get("Label") == "local.one-gpu-agent-evals.nightly"
      and p.get("ProgramArguments") == ["/bin/bash", "/Users/Shared/bench/repo/mac/nightly.sh"]
      and isinstance(when, dict) and set(when) == {"Hour", "Minute"} and first <= when["Hour"] <= last
      and p.get("RunAtLoad") is False and "ProcessType" not in p and "KeepAlive" not in p
      and all(v.startswith("/Users/Shared/bench/") for k, v in p.items() if k.endswith("Path")))
sys.exit(0 if ok else 1)
PY
then
  pass "the LaunchAgent starts the job once a night inside its hours, at normal priority, not at load"
else
  fail "the LaunchAgent starts the job outside its hours, at load, again and again, or at a lowered priority"
fi

exit "$failed"
