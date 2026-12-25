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
#   - outside the windows (Wednesday, starts 06:00 to 09:59 and 11:00 to
#     14:59 UTC) an hourly start runs nothing, pushes nothing and writes
#     nothing;
#   - inside one, one series runs, then status/nightly.json is pushed under
#     the runner's author, in UTC; a failed series, or one that exits 0 with
#     a unit not done, is tried again the next hour of the window, and once
#     one is whole the window does nothing more; the second window runs the
#     next plan, on the same day;
#   - a series starts only with the battery at 75 % or more, waits for the
#     next hour below it, and a Mac with no battery has no floor;
#   - a plan whose units are another plan's waits while that plan has a unit
#     that started the same day, so one plan's series fall on different days;
#   - a start already running, or a series already running, stops a second;
#   - the job never moves the bench's repository;
#   - the LaunchAgent starts it every hour, by no local hour, at its normal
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
if python3 -I - "$ROOT/mac/nightly.py" "$work/q" "$ROOT/mac/plans" <<'PY'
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
plan(11, units=[{"id": "../../outside"}])
ok.append(m.pick(plans, series, "2026-12-14")[:2] == ["bad", "m4pro-11"])
plan(11, units=[])
ok.append(m.pick(plans, series, "2026-12-14") == ["run", "m4pro-11", "0"])
# The real queue reads as one: every plan in mac/plans can be picked.
ok.append(m.pick(sys.argv[3], os.path.join(base, "none"), "2026-12-14") == ["run", "m4pro-1", str(len(m.queue(sys.argv[3])) - 1)])
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  pass "the queue: plans by number, done when every unit is, a begun one run again, not_before kept, a bad plan named"
else
  fail "the queue picks the wrong plan, runs one before its date, or runs one that cannot be run as it is"
fi

# Repeats: m4pro-2 is m4pro-1 unit for unit, m4pro-3 is not.
if python3 -I - "$ROOT/mac/nightly.py" "$work/r" <<'PY'
import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("nightly", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
plans, series = os.path.join(sys.argv[2], "plans"), os.path.join(sys.argv[2], "series")
os.makedirs(plans); os.makedirs(series)
units = [{"id": "a", "model": "x", "levels": [1, 2]}]
for n, u in ((1, units), (2, units), (3, [{"id": "b", "model": "y", "levels": [1, 2]}])):
    json.dump({"series": "m4pro-%d" % n, "units": u}, open(os.path.join(plans, "m4pro-%d.json" % n), "w"))
def finish(n, uid, started):
    d = os.path.join(series, "m4pro-%d" % n, "units", uid)
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "done"), "w").close()
    json.dump({"started": started}, open(os.path.join(d, "manifest.json"), "w"))
finish(1, "a", "2026-12-09T06:05:30Z")
ok = [m.pick(plans, series, "2026-12-09") == ["wait", "m4pro-2", "2026-12-10"],
      m.pick(plans, series, "2026-12-10") == ["run", "m4pro-2", "1"]]
finish(2, "a", "2026-12-10T06:05:30Z")
ok.append(m.pick(plans, series, "2026-12-10") == ["run", "m4pro-3", "0"])
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  pass "a repeat waits for the next day while the plan it repeats has a unit that started today; another plan does not"
else
  fail "two series of one plan can run on the same day, or a plan that repeats none waits"
fi

# A made-up bench: the job's own files, made-up plans, a results clone whose
# remote is a bare repository, and a stub series-job.sh that records its call.
bench="$work/bench"
mkdir -p "$bench/repo/mac/plans" "$bench/repo/scripts" "$bench/stub"
cp "$ROOT/mac/nightly.sh" "$ROOT/mac/nightly.py" "$ROOT/mac/names_check.sh" "$bench/repo/mac/"
cp "$ROOT/scripts/private_check.py" "$bench/repo/scripts/"
printf '{"series": "m4pro-1", "units": [{"id": "a"}]}\n' >"$bench/repo/mac/plans/m4pro-1.json"
printf '{"series": "m4pro-2", "units": [{"id": "a", "model": "second"}]}\n' >"$bench/repo/mac/plans/m4pro-2.json"
printf '{"series": "m4pro-3", "not_before": "2999-01-01", "units": [{"id": "a"}]}\n' >"$bench/repo/mac/plans/m4pro-3.json"
git -C "$bench/repo" init -q && git -C "$bench/repo" add -A \
  && git -C "$bench/repo" -c user.name=t -c user.email=t@t.invalid commit -q -m plans
git init -q --bare "$work/remote.git"
git clone -q "$work/remote.git" "$bench/results" 2>/dev/null
git -C "$bench/results" -c user.name=t -c user.email=t@t.invalid commit -q --allow-empty -m start
git -C "$bench/results" push -q origin HEAD 2>/dev/null
cat >"$bench/stub/series-job.sh" <<EOF
#!/bin/bash
echo "\$1" >>"$work/calls"
rc="\$(cat "$work/stub-rc" 2>/dev/null || echo 0)"
# skip: exit 0 with the unit not done, as a unit skipped for a busy Mac
[ "\$rc" = skip ] && exit 0
[ "\$rc" != 0 ] || { mkdir -p "$bench/results/series/\$1/units/a" && touch "$bench/results/series/\$1/units/a/done"; }
exit "\$rc"
EOF
chmod +x "$bench/stub/series-job.sh"
head0="$(git -C "$bench/repo" rev-parse HEAD)"
# NOW in UTC; the shell runs in a zone eight hours off UTC, so a time written
# by the zone shows. 2026-12-09 is a Wednesday.
# CHARGE is the battery's charge the job reads, 80 unless a test sets it;
# empty is a Mac with no battery.
at() { TZ=Etc/GMT+8 BENCH="$bench" PY=python3 SERIES_JOB="$bench/stub/series-job.sh" NIGHTLY_NOW="$1" NIGHTLY_CHARGE="${CHARGE-80}" bash "$bench/repo/mac/nightly.sh"; }
pushed() { git -C "$work/remote.git" show HEAD:status/nightly.json 2>/dev/null; }
calls() { wc -l <"$work/calls" 2>/dev/null | tr -d ' ' || echo 0; }
field() { python3 -I -c 'import json,sys; print(json.loads(sys.argv[1]).get(sys.argv[2], ""))' "$(pushed)" "$1" 2>/dev/null; }

for t in 2026-12-20T07:05 2026-12-20T12:05 2026-12-13T07:05 2026-12-09T05:59 2026-12-09T10:05 2026-12-16T15:05 2026-12-16T16:05; do at "$t"; done
if [ ! -e "$work/calls" ] && [ -z "$(pushed)" ] && [ ! -e "$bench/logs" ]; then
  pass "outside Monday to Saturday 06:00 to 09:59 and 11:00 to 14:59 UTC (on Sunday, before 06:00, from 10:00 to 10:59, after 14:59) an hourly start runs nothing, pushes nothing, writes nothing"
else
  fail "the job ran, pushed or wrote outside its window"
fi
inside() { python3 -I "$ROOT/mac/nightly.py" inside "$@"; }
if inside 2026-12-14T06:05 123456 6 9 && inside 2026-12-19T09:59 123456 6 9 \
   && ! inside 2026-12-13T07:05 123456 6 9 && ! inside 2026-12-15T07:05 3 6 9 \
   && inside 2026-12-16T07:05 3 6 9 && ! inside 2026-12-14T07:05 '' 6 9 \
   && ! inside 2026-12-14T07:05 8 6 9 && ! inside 2026-12-14T07:05 '1,2' 6 9; then
  pass "the window's days are a set of ISO weekdays: Monday and Saturday open, Sunday shut, a one-day set still one day, an empty or foreign set opens nothing"
else
  fail "the window's days are read wrong: Sunday opens, a weekday of the set stays shut, or a set that is not ISO weekdays opens a window"
fi
shut="$(inside 2026-12-14T11:05 123456 '' 14 2>&1)"; shut_rc=$?
if [ "$shut_rc" = 1 ] && [ -z "$shut" ]; then
  pass "a window whose first hour is left empty is shut, quietly"
else
  fail "a window with an empty first hour opens, or fails with an error (exit $shut_rc: $shut)"
fi

mkdir -p "$bench/state/nightly.lock"
at 2026-12-09T06:05
if [ ! -e "$work/calls" ]; then pass "a start still running stops a second one"; else fail "two starts ran at once"; fi
rmdir "$bench/state/nightly.lock"

# A process whose command line names the runner, as a series started by hand.
bash -c 'exec -a "python3 -I mac/run_series.py" sleep 30' &
busy=$!
sleep 1
at 2026-12-09T06:05
kill "$busy" 2>/dev/null; wait "$busy" 2>/dev/null
if [ ! -e "$work/calls" ]; then pass "a series already running stops the window's"; else fail "the job started a series beside one already running"; fi

echo 1 >"$work/stub-rc"
at 2026-12-09T06:05; rc1=$?
if [ "$rc1" = 1 ] && [ "$(calls)" = 1 ] && [ "$(field series_job_exit)" = 1 ]; then
  pass "a failed series is reported as failed in the status"
else
  fail "a failed series is not reported as such (exit $rc1)"
fi
echo skip >"$work/stub-rc"
at 2026-12-09T07:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls)" = 2 ] && [ "$(field action)" = incomplete ] && [ ! -e "$bench/state/window-done" ]; then
  pass "exit 0 with a unit not done leaves the window open and says the series is incomplete"
else
  fail "a series with a unit not done closed the window, or its status calls it whole (exit $rc)"
fi
echo 0 >"$work/stub-rc"
CHARGE='' at 2026-12-09T08:05; rc=$?
author="$(git -C "$work/remote.git" log -1 --format='%an <%ae>' 2>/dev/null)"
if [ "$rc" = 0 ] && [ "$(calls)" = 3 ] && [ ! -e "$bench/state/nightly.lock" ] \
   && [ "$(field action)" = run ] && [ "$(field plan)" = m4pro-1 ] && [ "$(field series_job_exit)" = 0 ] \
   && python3 -I -c 'import calendar,json,sys,re,time; d=json.loads(sys.argv[1]); sys.exit(0 if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", d["at"]) and abs(calendar.timegm(time.strptime(d["at"], "%Y-%m-%dT%H:%M:%SZ")) - time.time()) < 600 else 1)' "$(pushed)" \
   && [ "$author" = "m4pro-runner <m4pro-runner@users.noreply.invalid>" ]; then
  pass "the next hour of the window runs the failed series again, then pushes its status in UTC under the runner's author"
else
  fail "a failed series is not tried again within its window, or the status, its time or its author is wrong (exit $rc)"
fi
before="$(git -C "$work/remote.git" rev-parse HEAD)"
at 2026-12-09T09:05; at 2026-12-09T09:59
if [ "$(calls)" = 3 ] && [ "$(git -C "$work/remote.git" rev-parse HEAD)" = "$before" ]; then
  pass "one series a window: the later hours do nothing once it is done"
else
  fail "the window ran more than one series, or pushed again after its series"
fi

CHARGE=60 at 2026-12-09T11:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls)" = 3 ] && [ "$(field action)" = charging ] && [ "$(field window)" = 2 ] && [ "$(field plan)" = m4pro-2 ]; then
  pass "below 75 % the second window's series waits, and the status says it is charging"
else
  fail "a series started on a battery below 75 %, or the status does not say it waits (exit $rc)"
fi
at 2026-12-09T12:05; rc=$?
at 2026-12-09T13:05
if [ "$rc" = 0 ] && [ "$(calls)" = 4 ] && [ "$(tail -1 "$work/calls")" = m4pro-2 ] && [ "$(field window)" = 2 ] && [ "$(field action)" = run ]; then
  pass "the second window runs the next plan on the same day once the battery is back, and only one"
else
  fail "the second window runs nothing after the first window's series, or more than one (exit $rc)"
fi

at 2026-12-16T06:05
if [ "$(calls)" = 4 ] && [ "$(field action)" = wait ] && [ "$(field plan)" = m4pro-3 ] && [ "$(field detail)" = 2999-01-01 ]; then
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

# Every start above was handed its time; without one, the job reads the
# clock itself, and in UTC: the window must not follow the Mac's own zone.
# shellcheck disable=SC2016  # the line is matched as text, not expanded
if grep -qxF 'now="${NIGHTLY_NOW:-$(date -u +%Y-%m-%dT%H:%M)}"' "$ROOT/mac/nightly.sh" \
   && [ "$(grep -c 'date ' "$ROOT/mac/nightly.sh")" = "$(grep -c 'date -u ' "$ROOT/mac/nightly.sh")" ]; then
  pass "with no time handed to it, the job reads the clock in UTC, and every date it writes is UTC"
else
  fail "the job reads the window or writes a date on the Mac's own clock"
fi

if python3 -I - "$ROOT/mac/launchd/local.one-gpu-agent-evals.nightly.plist" "$ROOT/mac/nightly.sh" <<'PY2'
import plistlib, re, sys
p = plistlib.load(open(sys.argv[1], "rb"))
sh = open(sys.argv[2]).read()
default = lambda k: re.search(r'%s="\$\{%s:?-([0-9]+)\}"' % (k, k), sh).group(1)
when = p.get("StartCalendarInterval", {})
ok = (p.get("Label") == "local.one-gpu-agent-evals.nightly"
      and p.get("ProgramArguments") == ["/bin/bash", "/Users/Shared/bench/repo/mac/nightly.sh"]
      and isinstance(when, dict) and set(when) == {"Minute"}
      and (default("WINDOW_DAY"), default("WINDOW_FIRST"), default("WINDOW_LAST")) == ("123456", "6", "9")
      and (default("WINDOW2_FIRST"), default("WINDOW2_LAST"), default("MIN_CHARGE")) == ("11", "14", "75")
      and p.get("RunAtLoad") is False and "ProcessType" not in p and "KeepAlive" not in p
      and all(v.startswith("/Users/Shared/bench/") for k, v in p.items() if k.endswith("Path")))
sys.exit(0 if ok else 1)
PY2
then
  pass "the LaunchAgent starts the job hourly, the windows are Monday to Saturday 06 to 09 and 11 to 14 UTC with a 75 % floor, at normal priority, not at load"
else
  fail "the LaunchAgent names a local hour, starts at load, keeps the job alive or lowers its priority, or the window moved"
fi

exit "$failed"
