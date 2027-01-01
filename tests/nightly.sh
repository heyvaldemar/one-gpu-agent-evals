#!/usr/bin/env bash
# tests/nightly.sh - the Mac's series by night (mac/nightly.sh, mac/nightly.py,
# mac/window_check.py and the LaunchAgent that starts it), with no Mac: a
# made-up bench, stubs in place of series-job.sh, of the pause and of pmset,
# a clock in a file that the stubs move on, and a bare repository in place of
# the results' remote. It must hold that:
#   - the queue is mac/plans in the order of its numbers; a plan is done when
#     every unit has its done marker in the results clone, and one begun and
#     not finished is the one run again;
#   - a plan's not_before keeps it waiting until that UTC date, and a plan
#     that cannot be run as it is (a series not its file's name, a date that
#     is not one) is named, never run;
#   - a plan that must wait (not_before ahead, or a repeat whose plan started
#     a unit the same day) is passed over for the first later plan that may
#     run; wait comes only when none may, with the earliest date;
#   - a plan that says its own length (planned_seconds) runs only if it ends
#     by the window's end, the window's first series included; it is passed
#     over for the next plan, and a next plan left incomplete still reads so;
#   - once a repeat of such a plan is done whole, the window has to hold one
#     and a half times what the longest repeat took, and 60 s, never more than
#     planned_seconds; a repeat not whole, one that does not say both its
#     times and a plan that is not the same say nothing, and the job's own
#     check before a later series goes by the same length;
#   - a series' planned length is 60 s plus, a unit, (min_seconds + 30) a
#     level and 120 s, and a series fits when it ends by the window's end;
#   - outside the windows (every day, Sunday included, starts 06:00 to 10:59
#     and 11:00 to 15:59 UTC) an hourly start runs nothing, pushes nothing
#     and writes nothing. The tests after that one give the job hours of their
#     own, 06 to 09 and 11 to 14, with a closed hour between the windows;
#   - the night window (window 3) is shut with no $BENCH/window3 and with a
#     file that is not one line "FIRST LAST [DAYS]", which the log of a day
#     window names; with "16 4" it opens at 16:00, 23:59, 00:00 and 04:59 UTC
#     and is shut at 05:00 and 15:59, its hours after midnight belonging to
#     the day it began, by its weekdays and by its date: a series at 01:00
#     UTC on 29 December is window 3 of 28 December, in the state and the
#     status;
#   - window 3 runs behaviour series only: it passes over a speed plan for
#     the behaviour plan behind it, says when only speed plans are left
#     (day), and starts a series, the first included, only if its planned
#     length ends by 05:00 UTC the next day; it neither asks
#     mac/window_check.py nor keeps to its hold;
#   - a repeat stays out of the night window its twin ran in, on either side
#     of midnight, and out of every window on its twin's UTC date, and runs
#     in the next night window once that date is over;
#   - in window 3 a plan not yet due (wait) or a missing model file
#     (missing) does not close the window: the next hour asks again, and the
#     status is pushed only when it changed;
#   - a plan whose model or embedding file is not in its models_dir is passed
#     over for the next without failing, named in the log, and the status
#     names the model when nothing else may run (missing);
#   - inside one, a failed series, or one that exits 0 with a unit not done,
#     is tried again the next hour of the window; after a whole series the job
#     pauses 5 minutes and runs the next plan, two, three or more in a window,
#     each with its status pushed under the runner's author, in UTC, with its
#     place in the window; it starts none that would end after the window's
#     end, and then the window does nothing more;
#   - a series starts only with the battery at 75 % or more, before every
#     series: below it the job stops without closing the window and the next
#     hour carries on filling it; a Mac with no battery has no floor;
#   - mac/window_check.py passes a later series' value not worse than the
#     first series' median by more than their spread, fails one that is,
#     skips a unit with fewer than two first series, and reads only
#     240-second levels, done units, the top level and starts in a day
#     window, never the night window's;
#   - its failure starts nothing more in that window and brings back one
#     series a window, in the status too, until it passes again;
#   - a start already running, or a series already running, stops a second;
#     a lock 13 hours old, as long as the night window, still does, and one
#     16 hours old is let go;
#   - the job never moves the bench's repository;
#   - the LaunchAgent starts it every hour, by no local hour, at its normal
#     priority, not at load, and from /Users/Shared/bench; windows 1 and 2
#     open every day, Sunday included, by default.
# tests/nightly-plants.tsv breaks these in turn; this test must notice.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d "${TMPDIR:-/tmp}/nightly.XXXXXX")"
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
# A plan not yet due is passed over for the next; with none due, the
# earliest date, not the first plan's.
plan(9, not_before="2026-12-15")
ok.append(m.pick(plans, series, "2026-12-13") == ["run", "m4pro-10", "0"])
plan(10, not_before="2026-12-14")
ok.append(m.pick(plans, series, "2026-12-13") == ["wait", "m4pro-10", "2026-12-14"])
ok.append(m.pick(plans, series, "2026-12-14") == ["run", "m4pro-10", "0"])
ok.append(m.pick(plans, series, "2026-12-15") == ["run", "m4pro-9", "1"])
finish(9); finish(10)
ok.append(m.pick(plans, series, "2026-12-15") == ["empty"])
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
ok.append(m.pick(sys.argv[3], os.path.join(base, "none"), "2026-12-14") == ["run", m.queue(sys.argv[3])[0], str(len(m.queue(sys.argv[3])) - 1)])
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  pass "the queue: plans by number, done when every unit is, a begun one run again, not_before kept and passed over, wait at the earliest date, a bad plan named"
else
  fail "the queue picks the wrong plan, runs one before its date, stalls behind one not yet due, or runs one that cannot be run as it is"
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
# The repeat is passed over for the plan after it, and runs the next day.
ok = [m.pick(plans, series, "2026-12-09") == ["run", "m4pro-3", "0"],
      m.pick(plans, series, "2026-12-10") == ["run", "m4pro-2", "1"]]
finish(3, "b", "2026-12-09T06:40:10Z")
# With nothing else left, the repeat waits for the next day.
ok.append(m.pick(plans, series, "2026-12-09") == ["wait", "m4pro-2", "2026-12-10"])
finish(2, "a", "2026-12-10T06:05:30Z")
ok.append(m.pick(plans, series, "2026-12-10") == ["empty"])
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  pass "a repeat waits for the next day while the plan it repeats has a unit that started today, and the plan after it runs meanwhile"
else
  fail "two series of one plan can run on the same day, a plan that repeats none waits, or the queue stalls behind a waiting repeat"
fi

# same: two statuses that differ only in their time are the same; a
# different action or detail, or a second file that is missing or not JSON,
# is not. Checked on files written here, so no clock decides it.
mkdir -p "$work/same"
printf '{"action": "wait", "at": "2026-12-28T16:05:00Z", "detail": "2026-12-29"}\n' >"$work/same/a.json"
printf '{"action": "wait", "at": "2026-12-28T17:05:09Z", "detail": "2026-12-29"}\n' >"$work/same/b.json"
printf '{"action": "run", "at": "2026-12-28T17:05:09Z", "detail": "2026-12-29"}\n' >"$work/same/c.json"
printf '{"action": "wait", "at": "2026-12-28T17:05:09Z", "detail": "2026-12-30"}\n' >"$work/same/d.json"
printf 'not json\n' >"$work/same/e.json"
python3 -I "$ROOT/mac/nightly.py" same "$work/same/a.json" "$work/same/b.json"; s_time=$?
python3 -I "$ROOT/mac/nightly.py" same "$work/same/a.json" "$work/same/c.json"; s_action=$?
python3 -I "$ROOT/mac/nightly.py" same "$work/same/a.json" "$work/same/d.json"; s_detail=$?
python3 -I "$ROOT/mac/nightly.py" same "$work/same/a.json" "$work/same/none.json"; s_none=$?
python3 -I "$ROOT/mac/nightly.py" same "$work/same/a.json" "$work/same/e.json"; s_bad=$?
if [ "$s_time" = 0 ] && [ "$s_action" = 1 ] && [ "$s_detail" = 1 ] && [ "$s_none" = 1 ] && [ "$s_bad" = 1 ]; then
  pass "same: statuses that differ only in their time are the same; another action or detail, a missing file or one that is not JSON is not"
else
  fail "same answers wrong: time $s_time, action $s_action, detail $s_detail, missing $s_none, not JSON $s_bad (want 0 1 1 1 1)"
fi

# The planned length and the fit inside a window.
if python3 -I - "$ROOT/mac/nightly.py" <<'PY'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("nightly", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
four = {"id": "a", "levels": [1, 2, 4, 8], "min_seconds": 240}
ok = [m.length({"units": [four]}) == 1260,
      # 60 + 2 x (4 x 270 + 120) + (2 x (30 + 30) + 120), min_seconds 30 by default
      m.length({"units": [four, dict(four, id="b"), {"id": "c", "levels": [1, 2]}]}) == 2700,
      m.fits("2026-12-09T09:39", "1260", "9")[0] is True,
      m.fits("2026-12-09T09:39:01", "1260", "9")[0] is False,
      m.fits("2026-12-09T14:39:00", "1260", "14")[0] is True,
      m.fits("2026-12-09T14:40", "1260", "14")[0] is False,
      m.fits("2026-12-09T09:40", "", "9") is None,
      # A plan measured by attempts says its own length; anything else in
      # the field leaves the levels' formula.
      m.length({"planned_seconds": 10800, "units": [four]}) == 10800,
      m.length({"planned_seconds": True, "units": [four]}) == 1260,
      m.length({"planned_seconds": 0, "units": [four]}) == 1260,
      m.length({"planned_seconds": "10800", "units": [four]}) == 1260]
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  pass "a series' planned length is 60 s and, a unit, (min_seconds + 30) a level and 120 s; it fits when it ends by the window's end"
else
  fail "the planned length or the fit inside a window is computed wrong"
fi

# "queue_first": true puts a plan before every plan without it, in the order
# of their numbers among themselves; pick then runs it first.
if python3 -I - "$ROOT/mac/nightly.py" "$work/qf" <<'PY'
import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("nightly", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
plans, series = os.path.join(sys.argv[2], "plans"), os.path.join(sys.argv[2], "series")
os.makedirs(plans); os.makedirs(series)
for n, extra in ((1, {}), (2, {}), (9, {"queue_first": True}), (12, {"queue_first": True}), (14, {"queue_first": "yes"})):
    p = {"series": "m4pro-%d" % n, "units": [{"id": "u%d" % n}]}
    p.update(extra)
    json.dump(p, open(os.path.join(plans, "m4pro-%d.json" % n), "w"))
ok = [m.queue(plans) == ["m4pro-9", "m4pro-12", "m4pro-1", "m4pro-2", "m4pro-14"],
      m.pick(plans, series, "2026-12-29") == ["run", "m4pro-9", "4"]]
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  pass "a plan that says queue_first runs before the others, by number among themselves; only true counts"
else
  fail "queue_first does not put a plan first in the queue, or a value other than true does"
fi

# A plan that says its own length is held to the window's end by pick itself.
if python3 -I - "$ROOT/mac/nightly.py" "$work/ql" <<'PY'
import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("nightly", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
plans, series = os.path.join(sys.argv[2], "plans"), os.path.join(sys.argv[2], "series")
os.makedirs(plans); os.makedirs(series)
def plan(n, **kw):
    json.dump(dict({"series": "m4pro-%d" % n, "units": [{"id": "u%d" % n}]}, **kw),
              open(os.path.join(plans, "m4pro-%d.json" % n), "w"))
plan(1)
plan(9, queue_first=True, planned_seconds=10700)
day = "2026-12-29"
def pick(t, last="9"): return m.pick(plans, series, day, day + "T" + t, last)
# 10700 s is 2:58:20: to the second it ends at 10:00 from 07:01:40.
ok = [pick("06:05:00") == ["run", "m4pro-9", "1"],
      pick("07:01:40") == ["run", "m4pro-9", "1"],
      pick("07:01:41") == ["run", "m4pro-1", "0"],
      pick("11:05:00", "14") == ["run", "m4pro-9", "1"],
      # A plan that does not say its length may open a window at any hour.
      pick("09:59:00") == ["run", "m4pro-1", "0"],
      # With no time given, nothing is held to one.
      m.pick(plans, series, day) == ["run", "m4pro-9", "1"],
      pick("late")[0] == "bad", pick("06:05:00", "")[0] == "bad"]
plan(1, not_before="2027-01-05")
ok += [pick("08:05:00") == ["full", "m4pro-9", "10700"],
       pick("06:05:00") == ["run", "m4pro-9", "1"]]
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  pass "a plan that says its own length runs only if it ends by the window's end, and is passed over for the next one when it does not"
else
  fail "a plan that says its own length starts where the window cannot hold it, or one that fits is passed over"
fi

# A repeat done whole says how long the next one takes.
if python3 -I - "$ROOT/mac/nightly.py" "$work/ml" <<'PY'
import importlib.util, json, os, shutil, sys
spec = importlib.util.spec_from_file_location("nightly", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
plans, series = os.path.join(sys.argv[2], "plans"), os.path.join(sys.argv[2], "series")
os.makedirs(plans); os.makedirs(series)
two = [{"id": "a", "evals": True}, {"id": "b", "evals": True}]
def plan(n, **kw):
    p = dict({"series": "m4pro-%d" % n, "_about": "series %d" % n, "planned_seconds": 14100, "units": two}, **kw)
    json.dump({k: v for k, v in p.items() if v is not None}, open(os.path.join(plans, "m4pro-%d.json" % n), "w"))
def unit(n, uid, started, ended, day="2026-12-20"):
    d = os.path.join(series, "m4pro-%d" % n, "units", uid)
    os.makedirs(d, exist_ok=True)
    says = {"started": "%sT%sZ" % (day, started)}
    if ended:
        says["ended"] = "%sT%sZ" % (day, ended)
    json.dump(says, open(os.path.join(d, "manifest.json"), "w"))
    open(os.path.join(d, "done"), "w").close()
def takes(n=1): return m.length(json.load(open(os.path.join(plans, "m4pro-%d.json" % n))), plans, series)
def pick(t): return m.pick(plans, series, "2026-12-29", "2026-12-29T" + t, "10", "6")
for n in (1, 2, 3):
    plan(n)
ok = [takes() == 14100, pick("08:00:00") == ["full", "m4pro-1", "14100"]]
# From the first unit's start to the last one's end: 4000 s, then 5000 s in
# the third series. 5000 s and half again and 60 s is 7560 s.
unit(2, "a", "06:00:00", "06:30:00"); unit(2, "b", "06:31:00", "07:06:40")
ok += [takes() == 6060, pick("08:00:00") == ["run", "m4pro-1", "1"]]
later = "2026-12-21"
unit(3, "a", "06:00:00", "06:30:00", later); unit(3, "b", "06:31:00", "07:23:20", later)
ok += [takes() == 7560,
       pick("08:54:00") == ["run", "m4pro-1", "0"],
       pick("08:54:01") == ["full", "m4pro-1", "7560"],
       # With no results named, the plan's own length.
       m.length(json.load(open(os.path.join(plans, "m4pro-1.json")))) == 14100]
# Never more than the plan's own length: 12000 s and half again is above it.
unit(3, "b", "06:31:00", "09:20:00", later)
ok.append(takes() == 14100)
# Not whole, or silent about an end: it says nothing, and the other does.
unit(3, "b", "06:31:00", "07:23:20", later)
os.remove(os.path.join(series, "m4pro-3", "units", "b", "done"))
ok.append(takes() == 6060)
unit(3, "b", "06:31:00", None, later)
ok.append(takes() == 6060)
shutil.rmtree(os.path.join(series, "m4pro-3"))
# The same units under another length of the plan are another series; one that
# differs only in its place in the queue is the same.
plan(2, planned_seconds=9000)
ok.append(takes() == 14100)
plan(2, queue_first=True, not_before="2026-12-19")
ok.append(takes() == 6060)
# A speed plan does not say its length, and its repeats change nothing.
plan(1, planned_seconds=None); plan(2, planned_seconds=None)
ok.append(takes() == 300)
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  pass "once a repeat is done whole, a plan that says its length is held to one and a half times what the longest repeat took, and never to more than it says"
else
  fail "a repeat's own time is not what the window has to hold, or a repeat not whole or not the same is taken for one"
fi

# The night window, from 16 to 4: its date, its end the next day, behaviour
# series only. 2026-12-28 is a Monday.
if python3 -I - "$ROOT/mac/nightly.py" "$work/n3" <<'PY'
import datetime, importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("nightly", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
plans, series = os.path.join(sys.argv[2], "plans"), os.path.join(sys.argv[2], "series")
os.makedirs(plans); os.makedirs(series)
def plan(n, evals=True, **kw):
    u = {"id": "u%d" % n, "model": "m%d" % n}
    if evals:
        u["evals"] = True
    else:
        u.update(levels=[1, 2, 4, 8], min_seconds=240)
    p = {"series": "m4pro-%d" % n, "units": [u]}
    if evals:
        p["planned_seconds"] = 3000
    p.update(kw)
    json.dump({k: v for k, v in p.items() if v is not None}, open(os.path.join(plans, "m4pro-%d.json" % n), "w"))
D = datetime.datetime
day = "2026-12-28"
def pick(t, kind="evals"): return m.pick(plans, series, day, t, "4", "16", kind)
ok = [m.began(D(2026, 12, 29, 1, 0), 16, 4) == datetime.date(2026, 12, 28),
      m.began(D(2026, 12, 29, 4, 59), 16, 4) == datetime.date(2026, 12, 28),
      m.began(D(2026, 12, 28, 16, 0), 16, 4) == datetime.date(2026, 12, 28),
      m.began(D(2026, 12, 29, 7, 0), 6, 9) == datetime.date(2026, 12, 29),
      # 10800 s from 02:00 ends at 05:00 the next day, to the second.
      m.fits("2026-12-29T02:00", "10800", "4", "16", day)[0] is True,
      m.fits("2026-12-29T02:00:01", "10800", "4", "16", day)[0] is False,
      m.fits("2026-12-28T22:05", "10400", "4", "16", day)[0] is True,
      m.fits("2026-12-28T22:05", "10400", "4", "16", day)[2] == D(2026, 12, 29, 5, 0),
      m.fits("2026-12-28T20:00", "10800", "4", "16")[2] == D(2026, 12, 29, 5, 0),
      m.fits("2026-12-29T02:00:01", "10800", "4", "16")[0] is False,
      m.fits("2026-12-29T02:00", "10800", "4", "16", "28.12.2026") is None]
# A speed plan first in the queue is passed over for the behaviour plan
# behind it; a day window runs it.
plan(1, evals=False)
plan(2)
ok += [pick("2026-12-28T22:05") == ["run", "m4pro-2", "0"],
       pick("2026-12-28T22:05", "any") == ["run", "m4pro-1", "1"],
       # 3000 s from 04:30 would end at 05:20.
       pick("2026-12-29T04:30") == ["full", "m4pro-2", "3000"],
       pick("2026-12-28T22:05", "night")[0] == "bad"]
# A plan with a speed unit beside an evals one, and one that does not say its
# length, are not the night window's either.
plan(3, queue_first=True, planned_seconds=600, units=[{"id": "x", "evals": True}, {"id": "y", "levels": [1]}])
plan(4, queue_first=True, planned_seconds=None)
ok.append(pick("2026-12-28T22:05") == ["run", "m4pro-2", "0"])
d = os.path.join(series, "m4pro-2", "units", "u2"); os.makedirs(d); open(os.path.join(d, "done"), "w").close()
ok.append(pick("2026-12-28T22:05") == ["day", "m4pro-3"])
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  pass "the night window: its date is the day it began, it ends at 05:00 the next day, and it runs behaviour plans that say their length, passing over speed plans, and says day when only those are left"
else
  fail "the night window's date or end is wrong, or it runs a speed plan, a mixed plan or one with no length of its own"
fi

# Repeats in the night window: m4pro-12 is m4pro-11 unit for unit.
if python3 -I - "$ROOT/mac/nightly.py" "$work/n3t" <<'PY'
import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("nightly", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
plans, series = os.path.join(sys.argv[2], "plans"), os.path.join(sys.argv[2], "series")
os.makedirs(plans); os.makedirs(series)
units = [{"id": "q", "model": "x", "evals": True}]
for n, u in ((11, units), (12, units), (13, [{"id": "r", "model": "y", "evals": True}])):
    json.dump({"series": "m4pro-%d" % n, "planned_seconds": 3000, "units": u}, open(os.path.join(plans, "m4pro-%d.json" % n), "w"))
def ran(n, uid, started):
    d = os.path.join(series, "m4pro-%d" % n, "units", uid)
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "done"), "w").close()
    json.dump({"started": started}, open(os.path.join(d, "manifest.json"), "w"))
def night(t, day="2026-12-28"): return m.pick(plans, series, day, t, "4", "16", "evals")
def morning(t): return m.pick(plans, series, "2026-12-29", t, "9", "6", "any")
# The twin before midnight: its repeat stays out of the rest of the window on
# both sides of midnight, and runs in the next morning's.
ran(11, "q", "2026-12-28T22:10:00Z")
ok = [night("2026-12-28T23:30") == ["run", "m4pro-13", "0"],
      night("2026-12-29T01:05") == ["run", "m4pro-13", "0"],
      morning("2026-12-29T06:05") == ["run", "m4pro-12", "1"]]
# The twin after midnight, in window 3 of 28 December: by its UTC date alone
# the repeat could run at 03:05 in the same window and would be kept out of
# window 3 of 29 December. Dated by its window it stays out of window 3 of
# 28 December and of 29 December's day windows (by their date, as before),
# and runs in window 3 of 29 December, on either side of midnight.
ran(11, "q", "2026-12-29T00:30:00Z")
ok += [night("2026-12-29T03:05") == ["run", "m4pro-13", "0"],
       morning("2026-12-29T06:05") == ["run", "m4pro-13", "0"]]
ran(13, "r", "2026-12-29T01:00:00Z")
ok += [night("2026-12-29T03:05") == ["wait", "m4pro-12", "2026-12-29"],
       morning("2026-12-29T06:05") == ["wait", "m4pro-12", "2026-12-30"],
       # Window 3 of 29 December: until 00:00 UTC it is the twin's UTC
       # date, which ADR 8 keeps apart; after midnight the repeat runs.
       night("2026-12-29T16:00", "2026-12-29") == ["wait", "m4pro-12", "2026-12-30"],
       night("2026-12-30T01:05", "2026-12-29") == ["run", "m4pro-12", "0"]]
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  pass "a repeat stays out of the night window its twin ran in, on either side of midnight, and out of every window on its twin's UTC date, and runs in the next night window after 00:00 UTC"
else
  fail "two series of one plan can run in one night window across midnight or on one UTC date, or the next night window keeps the repeat out after midnight"
fi

# A plan whose model file is not on the bench: m4pro-1 names models a and b
# in models_dir, m4pro-2 model c and an embedding file, m4pro-3 none.
if python3 -I - "$ROOT/mac/nightly.py" "$work/mf" <<'PY' 2>"$work/mf.err"
import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("nightly", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
base = sys.argv[2]
plans, series, models = (os.path.join(base, d) for d in ("plans", "series", "models"))
for d in (plans, series, models):
    os.makedirs(d)
def plan(n, **kw):
    json.dump(dict({"series": "m4pro-%d" % n}, **kw), open(os.path.join(plans, "m4pro-%d.json" % n), "w"))
def have(name): open(os.path.join(models, name), "w").close()
def finish(n, *units):
    for u in units:
        d = os.path.join(series, "m4pro-%d" % n, "units", u)
        os.makedirs(d); open(os.path.join(d, "done"), "w").close()
plan(1, models_dir=models, units=[{"id": "u1", "model": "a"}, {"id": "u2", "model": "b"}])
plan(2, models_dir=models, units=[{"id": "u3", "model": "c"}],
     embed={"model": "nomic", "file": os.path.join(models, "nomic.gguf")})
plan(3, units=[{"id": "u4", "model": "d"}])
day = "2026-12-29"
def pick(): return m.pick(plans, series, day, day + "T07:05", "9", "6", "any")
have("a.gguf")
ok = [pick() == ["run", "m4pro-3", "0"],
      # With no time given (a person asking), nothing is checked.
      m.pick(plans, series, day) == ["run", "m4pro-1", "2"]]
have("b.gguf"); have("c.gguf")
ok.append(pick() == ["run", "m4pro-1", "2"])
finish(1, "u1", "u2")
ok.append(pick() == ["run", "m4pro-3", "0"])
finish(3, "u4")
ok.append(pick() == ["missing", "m4pro-2", "nomic"])
have("nomic.gguf")
ok.append(pick() == ["run", "m4pro-2", "0"])
print(ok, file=sys.stderr)
sys.exit(0 if all(ok) else 1)
PY
then
  if grep -q '^m4pro-1 is passed over: the file of model b is not in its models_dir$' "$work/mf.err" \
     && grep -q '^m4pro-2 is passed over: the file of model nomic is not in its models_dir$' "$work/mf.err"; then
    pass "a plan whose model or embedding file is not in its models_dir is passed over for the next, named on stderr, and missing when nothing else may run"
  else
    fail "a plan passed over for a missing model file is not named on stderr: $(cat "$work/mf.err")"
  fi
else
  fail "a plan whose model file is missing is run, or holds the queue behind it, or one whose files are there is passed over: $(cat "$work/mf.err")"
fi

# mac/window_check.py on a made-up results tree. m4pro-80, -82 and -83 open
# their days, m4pro-81 and -84 follow one; m4pro-85 started outside both.
wc_tree() {
python3 -I - "$1" "$2" <<'PY'
import json, os, sys
root, later_out = sys.argv[1], float(sys.argv[2])
def unit(series, uid, started, top, low=(30.0, 40.0), held=240, done=True):
    d = os.path.join(root, series, "units", uid)
    os.makedirs(d, exist_ok=True)
    json.dump({"started": started}, open(os.path.join(d, "manifest.json"), "w"))
    levels = [{"concurrency": 1, "calls_per_min": low[0], "out_tokens_per_s": low[1]},
              {"concurrency": 8, "calls_per_min": top[0], "out_tokens_per_s": top[1]}]
    json.dump({"levels": levels, "min_seconds": float(held)}, open(os.path.join(d, "capacity.json"), "w"))
    if done:
        open(os.path.join(d, "done"), "w").close()
# x: first series 100, 103, 101 tokens a second (median 101, spread 3) and
# 70, 72, 71 calls a minute (median 71, spread 2).
unit("m4pro-80", "x", "2026-12-14T06:05:30Z", (70.0, 100.0))
unit("m4pro-80", "y", "2026-12-14T06:30:00Z", (20.0, 50.0))
unit("m4pro-80", "z", "2026-12-14T06:50:00Z", (20.0, 100.0), held=30)
unit("m4pro-80", "w", "2026-12-14T07:10:00Z", (20.0, 100.0))
unit("m4pro-81", "x", "2026-12-14T07:40:00Z", (69.5, later_out), low=(5.0, 5.0))
unit("m4pro-81", "y", "2026-12-14T08:00:00Z", (2.0, 10.0))
unit("m4pro-81", "z", "2026-12-14T08:20:00Z", (2.0, 10.0), held=30)
unit("m4pro-81", "w", "2026-12-14T08:40:00Z", (2.0, 10.0), done=False)
unit("m4pro-82", "x", "2026-12-15T06:05:30Z", (72.0, 103.0))
unit("m4pro-82", "z", "2026-12-15T06:30:00Z", (20.0, 100.0), held=30)
unit("m4pro-82", "w", "2026-12-15T06:50:00Z", (20.0, 100.0))
unit("m4pro-83", "x", "2026-12-16T11:05:30Z", (71.0, 101.0))
unit("m4pro-84", "x", "2026-12-16T12:00:00Z", (80.0, 110.0), low=(5.0, 5.0))
unit("m4pro-85", "x", "2026-12-16T03:00:00Z", (1.0, 1.0))
# It opened window 2 of a day that m4pro-82 had opened: a later value.
unit("m4pro-89", "x", "2026-12-15T11:05:00Z", (70.0, 99.0))
# The night window's: a series that opens it at 16:00, one after it at 22:00,
# and one after midnight. None is a first or a later value.
unit("m4pro-86", "x", "2026-12-16T16:00:00Z", (1.0, 1.0))
unit("m4pro-87", "x", "2026-12-16T22:00:00Z", (1.0, 1.0))
unit("m4pro-88", "x", "2026-12-17T04:59:00Z", (1.0, 1.0))
PY
}
wc_tree "$work/wc-pass" 98.5
wc_tree "$work/wc-fail" 97
wc_pass="$(python3 -I "$ROOT/mac/window_check.py" "$work/wc-pass")"; wc_pass_rc=$?
wc_fail="$(python3 -I "$ROOT/mac/window_check.py" "$work/wc-fail")"; wc_fail_rc=$?
if [ "$wc_pass_rc" = 0 ] && [ "$(grep -c '^PASS  ' <<<"$wc_pass")" = 6 ] && [ "$(grep -c '^FAIL  ' <<<"$wc_pass")" = 0 ] \
   && grep -q '^PASS  x out_tokens_per_s in m4pro-81 (2026-12-14 window 1, place 2): 98.5; .*median 101.0, their spread 3.0 ' <<<"$wc_pass" \
   && grep -q '^PASS  x out_tokens_per_s in m4pro-84 (2026-12-16 window 2, place 2): 110.0;' <<<"$wc_pass" \
   && grep -q '^PASS  x out_tokens_per_s in m4pro-89 (2026-12-15 window 2, place 2): 99.0;' <<<"$wc_pass"; then
  pass "window_check: a later value no worse than the first series' median by more than their spread passes, a higher one too, and window 2's first is held to the day's"
else
  fail "window_check fails a later series inside the first series' spread, or one above their median (exit $wc_pass_rc): $wc_pass"
fi
if [ "$wc_fail_rc" = 1 ] && [ "$(grep -c '^FAIL  ' <<<"$wc_fail")" = 1 ] \
   && grep -q '^FAIL  x out_tokens_per_s in m4pro-81 (2026-12-14 window 1, place 2): 97.0; .*median 101.0, their spread 3.0 ' <<<"$wc_fail"; then
  pass "window_check: a later value worse than the first series' median by more than their spread fails, exit 1"
else
  fail "window_check passes a later series below the first series' spread (exit $wc_fail_rc): $wc_fail"
fi
if [ "$(grep -c '^SKIP  y ' <<<"$wc_pass")" = 2 ] && grep -q '^SKIP  y out_tokens_per_s in m4pro-81 .*1 first series, too few to judge' <<<"$wc_pass" \
   && ! grep -Eq '^[A-Z]+  [zw] |m4pro-85' <<<"$wc_pass$wc_fail"; then
  pass "window_check: a unit with fewer than two first series is skipped, not failed; 30-second levels, units not done and starts outside the windows are left out"
else
  fail "window_check judges a unit on one first series, or reads 30-second levels, a unit not done or a series started by hand"
fi
if ! grep -q 'm4pro-8[678]' <<<"$wc_pass$wc_fail"; then
  pass "window_check: series of the night window, at 16:00, 22:00 and 04:59 UTC, are neither a first nor a later value"
else
  fail "window_check counts a series of the night window as a first or a later value"
fi

# First series that agree to a tenth (200.0, 200.1, 200.0 tokens a second):
# noise of 0.3 % in a later one passes, a drop of 3 % fails. The threshold is
# their spread or 1 % of their median, whichever is larger.
wc_tight() {
python3 -I - "$1" "$2" <<'PY'
import json, os, sys
root, later = sys.argv[1], float(sys.argv[2])
def unit(series, started, top):
    d = os.path.join(root, series, "units", "n")
    os.makedirs(d, exist_ok=True)
    json.dump({"started": started}, open(os.path.join(d, "manifest.json"), "w"))
    json.dump({"levels": [{"concurrency": 8, "calls_per_min": top, "out_tokens_per_s": top}], "min_seconds": 240.0},
              open(os.path.join(d, "capacity.json"), "w"))
    open(os.path.join(d, "done"), "w").close()
unit("m4pro-70", "2026-12-14T06:05:30Z", 200.0)
unit("m4pro-71", "2026-12-15T06:05:30Z", 200.1)
unit("m4pro-72", "2026-12-16T06:05:30Z", 200.0)
unit("m4pro-73", "2026-12-16T07:00:00Z", later)
PY
}
wc_tight "$work/wc-noise" 199.4
wc_tight "$work/wc-drop" 194.0
wc_noise="$(python3 -I "$ROOT/mac/window_check.py" "$work/wc-noise")"; wc_noise_rc=$?
wc_drop="$(python3 -I "$ROOT/mac/window_check.py" "$work/wc-drop")"; wc_drop_rc=$?
if [ "$wc_noise_rc" = 0 ] && [ "$(grep -c '^PASS  n ' <<<"$wc_noise")" = 2 ] \
   && grep -q 'their spread 0.1 and 1 % of the median 2.0, so a threshold of 2.0 ' <<<"$wc_noise"; then
  pass "window_check: noise of 0.3 % below first series that agree to a tenth passes (threshold 1 % of the median)"
else
  fail "window_check fails a later series on 0.3 % of noise (exit $wc_noise_rc): $wc_noise"
fi
if [ "$wc_drop_rc" = 1 ] && [ "$(grep -c '^FAIL  n ' <<<"$wc_drop")" = 2 ]; then
  pass "window_check: a drop of 3 % below the first series fails, exit 1"
else
  fail "window_check passes a later series 3 % below the first series (exit $wc_drop_rc): $wc_drop"
fi

# A made-up bench: the job's own files, made-up plans of one unit each, 21
# minutes planned (four 240-second levels), a results clone whose remote is
# a bare repository, and stubs: series-job.sh records its call, takes
# stub-min minutes (30 unless a test says) on the clock, and marks the unit
# done; the pause records its seconds and moves the clock on; pmset prints
# the charge in a file.
bench="$work/bench"
clockf="$work/clock"
mkdir -p "$bench/repo/mac/plans" "$bench/repo/scripts" "$bench/stub/bin"
cp "$ROOT/mac/nightly.sh" "$ROOT/mac/nightly.py" "$ROOT/mac/window_check.py" "$ROOT/mac/names_check.sh" "$bench/repo/mac/"
cp "$ROOT/scripts/private_check.py" "$bench/repo/scripts/"
for n in 1 2 3 4 5 6 7 8 9 10 11; do
  printf '{"series": "m4pro-%d", "units": [{"id": "a", "model": "m%d", "levels": [1, 2, 4, 8], "min_seconds": 240}]}\n' "$n" "$n" \
    >"$bench/repo/mac/plans/m4pro-$n.json"
done
printf '{"series": "m4pro-12", "not_before": "2999-01-01", "units": [{"id": "a", "levels": [1, 2, 4, 8], "min_seconds": 240}]}\n' \
  >"$bench/repo/mac/plans/m4pro-12.json"
git -C "$bench/repo" init -q && git -C "$bench/repo" add -A \
  && git -C "$bench/repo" -c user.name=t -c user.email=t@t.invalid commit -q -m plans
git init -q --bare "$work/remote.git"
git clone -q "$work/remote.git" "$bench/results" 2>/dev/null
git -C "$bench/results" -c user.name=t -c user.email=t@t.invalid commit -q --allow-empty -m start
git -C "$bench/results" push -q origin HEAD 2>/dev/null
cat >"$work/advance.py" <<'PY'
import datetime, sys
t = datetime.datetime.fromisoformat(open(sys.argv[1]).read().strip())
open(sys.argv[1], "w").write((t + datetime.timedelta(seconds=int(sys.argv[2]))).strftime("%Y-%m-%dT%H:%M:%S") + "\n")
PY
cat >"$bench/stub/series-job.sh" <<EOF
#!/bin/bash
echo "\$1" >>"$work/calls"
rc="\$(cat "$work/stub-rc" 2>/dev/null || echo 0)"
python3 -I "$work/advance.py" "$clockf" "\$(( \$(cat "$work/stub-min" 2>/dev/null || echo 30) * 60 ))"
# charge-after: the charge a series leaves the battery at
[ ! -e "$work/charge-after" ] || mv "$work/charge-after" "$work/charge"
# skip: exit 0 with the unit not done, as a unit skipped for a busy Mac
[ "\$rc" = skip ] && exit 0
[ "\$rc" != 0 ] || { mkdir -p "$bench/results/series/\$1/units/a" && touch "$bench/results/series/\$1/units/a/done"; }
exit "\$rc"
EOF
cat >"$bench/stub/sleep" <<EOF
#!/bin/bash
echo "\$1" >>"$work/sleeps"
python3 -I "$work/advance.py" "$clockf" "\$1"
EOF
cat >"$bench/stub/bin/pmset" <<EOF
#!/bin/bash
printf "Now drawing from 'AC Power'\n -InternalBattery-0 (id=4653155)\t%s%%; charging; 1:02 remaining present: true\n" "\$(cat "$work/charge")"
EOF
chmod +x "$bench/stub/series-job.sh" "$bench/stub/sleep" "$bench/stub/bin/pmset"
head0="$(git -C "$bench/repo" rev-parse HEAD)"
# NOW in UTC; the job runs in a zone that is not UTC. 2026-12-09 is a
# Wednesday.
# CHARGE is the battery's charge the job reads, 80 unless a test sets it;
# empty is a Mac with no battery. at_pmset reads it from the pmset stub.
hours=(WINDOW_FIRST=6 WINDOW_LAST=9 WINDOW2_LAST=14)
at() { printf '%s\n' "$1" >"$clockf"; env ${hours[@]+"${hours[@]}"} TZ=Asia/Kathmandu BENCH="$bench" PY=python3 SERIES_JOB="$bench/stub/series-job.sh" NIGHTLY_SLEEP="$bench/stub/sleep" NIGHTLY_CLOCK="$clockf" NIGHTLY_NOW="$1" NIGHTLY_CHARGE="${CHARGE-80}" bash "$bench/repo/mac/nightly.sh"; }
at_pmset() { printf '%s\n' "$1" >"$clockf"; env "${hours[@]}" TZ=Asia/Kathmandu PATH="$bench/stub/bin:$PATH" BENCH="$bench" PY=python3 SERIES_JOB="$bench/stub/series-job.sh" NIGHTLY_SLEEP="$bench/stub/sleep" NIGHTLY_CLOCK="$clockf" NIGHTLY_NOW="$1" bash "$bench/repo/mac/nightly.sh"; }
pushed() { git -C "$work/remote.git" show "${1:-HEAD}:status/nightly.json" 2>/dev/null; }
calls() { wc -l <"$work/calls" 2>/dev/null | tr -d ' ' || echo 0; }
lastcalls() { tail -"$1" "$work/calls" 2>/dev/null | tr '\n' ' '; }
sleeps() { tr '\n' ' ' <"$work/sleeps" 2>/dev/null; }
field() { python3 -I -c 'import json,sys; print(json.loads(sys.argv[1]).get(sys.argv[2], ""))' "$(pushed "${2:-HEAD}")" "$1" 2>/dev/null; }
subjects() { git -C "$work/remote.git" log -"$1" --format=%s 2>/dev/null | tr '\n' '|'; }

own=("${hours[@]}"); hours=()
for t in 2026-12-09T05:05 2026-12-09T05:59 2026-12-16T16:00 2026-12-16T23:05 2026-12-20T05:59 2026-12-20T16:05; do at "$t"; done
hours=("${own[@]}")
if [ ! -e "$work/calls" ] && [ -z "$(pushed)" ] && [ ! -e "$bench/logs" ]; then
  pass "outside 06:00 to 10:59 and 11:00 to 15:59 UTC (before 06:00 and from 16:00, on Sunday too) an hourly start runs nothing, pushes nothing, writes nothing"
else
  fail "the job ran, pushed or wrote outside its window"
fi
inside() { python3 -I "$ROOT/mac/nightly.py" inside "$@"; }
if inside 2026-12-14T06:05 123456 6 9 && inside 2026-12-19T09:59 123456 6 9 \
   && ! inside 2026-12-13T07:05 123456 6 9 && ! inside 2026-12-15T07:05 3 6 9 \
   && inside 2026-12-16T07:05 3 6 9 && ! inside 2026-12-14T07:05 '' 6 9 \
   && ! inside 2026-12-14T07:05 8 6 9 && ! inside 2026-12-14T07:05 '1,2' 6 9; then
  pass "the window's days are a set of ISO weekdays: Monday and Saturday open, Sunday shut when the set leaves it out, a one-day set still one day, an empty or foreign set opens nothing"
else
  fail "the window's days are read wrong: a day the set leaves out opens, a weekday of the set stays shut, or a set that is not ISO weekdays opens a window"
fi
if inside 2026-12-28T16:00 1234567 16 4 && inside 2026-12-28T23:59 1234567 16 4 \
   && inside 2026-12-29T00:00 1234567 16 4 && inside 2026-12-29T04:59 1234567 16 4 \
   && ! inside 2026-12-29T05:00 1234567 16 4 && ! inside 2026-12-28T15:59 1234567 16 4 \
   && inside 2026-12-28T01:05 7 16 4 && ! inside 2026-12-28T01:05 1 16 4 \
   && inside 2026-12-27T04:59 6 16 4 && ! inside 2026-12-27T20:00 6 16 4 && inside 2026-12-27T20:00 7 16 4; then
  pass "a window from 16 to 4 crosses midnight: open at 16:00, 23:59, 00:00 and 04:59, shut at 05:00 and 15:59, and its hours after midnight belong to the day it began (Saturday's runs to Sunday 04:59)"
else
  fail "a window across midnight is read wrong: shut where it should be open, open at 05:00 or 15:59, or its hours after midnight go by the new day"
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
# Each runner: the question on a long context has its own (ADR 9), and so has
# the same question of a second model (ADR 11).
for runner in run_series run_long_context run_long_context_granite; do
  bash -c "exec -a 'python3 -I mac/$runner.py' sleep 30" &
  busy=$!
  sleep 1
  at 2026-12-09T06:05
  kill "$busy" 2>/dev/null; wait "$busy" 2>/dev/null
  if [ ! -e "$work/calls" ]; then pass "a series already running stops the window's: $runner.py"; else fail "the job started a series beside one $runner.py was running"; /bin/rm -f "$work/calls"; fi
done

echo 1 >"$work/stub-rc"
at 2026-12-09T06:05; rc1=$?
if [ "$rc1" = 1 ] && [ "$(calls)" = 1 ] && [ "$(field series_job_exit)" = 1 ] && [ "$(field place)" = 1 ] && [ ! -e "$work/sleeps" ]; then
  pass "a failed series is reported as failed in the status, at place 1, and nothing follows it"
else
  fail "a failed series is not reported as such, or the job went on after it (exit $rc1)"
fi
echo skip >"$work/stub-rc"
at 2026-12-09T07:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls)" = 2 ] && [ "$(field action)" = incomplete ] && [ ! -e "$bench/state/window-done" ] && [ ! -e "$work/sleeps" ]; then
  pass "exit 0 with a unit not done leaves the window open and says the series is incomplete"
else
  fail "a series with a unit not done closed the window, or its status calls it whole (exit $rc)"
fi

# 08:05, no battery: m4pro-1 to 08:35, pause to 08:40, m4pro-2 (21 minutes
# planned) fits and runs to 09:10, pause, m4pro-3 to 09:45, pause to 09:50,
# and m4pro-4 would end at 10:11.
echo 0 >"$work/stub-rc"
CHARGE='' at 2026-12-09T08:05; rc=$?
author="$(git -C "$work/remote.git" log -1 --format='%an <%ae>' 2>/dev/null)"
if [ "$rc" = 0 ] && [ "$(calls)" = 5 ] && [ "$(lastcalls 3)" = "m4pro-1 m4pro-2 m4pro-3 " ] && [ ! -e "$bench/state/nightly.lock" ] \
   && [ "$(subjects 4)" = "window 2026-12-09 1: full m4pro-4 place 4|window 2026-12-09 1: run m4pro-3 place 3|window 2026-12-09 1: run m4pro-2 place 2|window 2026-12-09 1: run m4pro-1 place 1|" ] \
   && [ "$(field place HEAD~1)" = 3 ] && [ "$(field series_job_exit HEAD~1)" = 0 ] && [ "$(field plan HEAD~1)" = m4pro-3 ] \
   && python3 -I -c 'import calendar,json,sys,re,time; d=json.loads(sys.argv[1]); sys.exit(0 if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", d["at"]) and abs(calendar.timegm(time.strptime(d["at"], "%Y-%m-%dT%H:%M:%SZ")) - time.time()) < 600 else 1)' "$(pushed)" \
   && [ "$author" = "m4pro-runner <m4pro-runner@users.noreply.invalid>" ]; then
  pass "the next hour runs the failed series again, then two more back to back in the same window, each pushing its status with its place, in UTC, under the runner's author"
else
  fail "a window does not fill with series back to back, or a status, its place, its time or its author is wrong (exit $rc, calls $(lastcalls 5), $(subjects 4))"
fi
if [ "$(sleeps)" = "300 300 300 " ]; then
  pass "after each whole series the job pauses 5 minutes before it picks the next"
else
  fail "the pause between series is not taken, or not 5 minutes ($(sleeps))"
fi
if [ "$(field action)" = full ] && [ "$(field plan)" = m4pro-4 ] && [ "$(field filled)" = 3 ] \
   && [ "$(cat "$bench/state/window-done" 2>/dev/null)" = "2026-12-09 1" ] && grep -q 'planned to end 2026-12-09T10:11:00Z' "$bench"/logs/nightly-2026-12.log; then
  pass "no series starts that would end after 10:00 UTC: the window is full and closes"
else
  fail "a series started that the window cannot hold, or the window stays open after it is full"
fi
before="$(git -C "$work/remote.git" rev-parse HEAD)"
at 2026-12-09T09:05; at 2026-12-09T09:59
if [ "$(calls)" = 5 ] && [ "$(git -C "$work/remote.git" rev-parse HEAD)" = "$before" ]; then
  pass "once a window is closed, its later hours do nothing"
else
  fail "a closed window ran a series again, or pushed again"
fi

CHARGE=60 at 2026-12-09T11:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls)" = 5 ] && [ "$(field action)" = charging ] && [ "$(field window)" = 2 ] && [ "$(field plan)" = m4pro-4 ] && [ "$(field place)" = 1 ]; then
  pass "below 75 % the second window's series waits, and the status says it is charging"
else
  fail "a series started on a battery below 75 %, or the status does not say it waits (exit $rc)"
fi
# 12:05: m4pro-4 runs and leaves the battery at 70 %; m4pro-5 fits but waits.
echo 80 >"$work/charge"; echo 70 >"$work/charge-after"
at_pmset 2026-12-09T12:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls)" = 6 ] && [ "$(lastcalls 1)" = "m4pro-4 " ] && [ "$(field action)" = charging ] \
   && [ "$(field plan)" = m4pro-5 ] && [ "$(field place)" = 2 ] && [ "$(field detail)" = "battery 70% below 75%" ] \
   && [ "$(cat "$bench/state/window-done" 2>/dev/null)" != "2026-12-09 2" ]; then
  pass "the battery's floor, read from pmset, is held before every series: below it between series the job stops without closing the window"
else
  fail "a series after the first started on a battery below 75 %, or the window closed while it charged (exit $rc)"
fi
# 13:05: the window carries on at place 2: m4pro-5, -6 and -7, and m4pro-8
# would end at 15:11.
echo 80 >"$work/charge"
at_pmset 2026-12-09T13:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls)" = 9 ] && [ "$(lastcalls 3)" = "m4pro-5 m4pro-6 m4pro-7 " ] \
   && [ "$(subjects 4)" = "window 2026-12-09 2: full m4pro-8 place 5|window 2026-12-09 2: run m4pro-7 place 4|window 2026-12-09 2: run m4pro-6 place 3|window 2026-12-09 2: run m4pro-5 place 2|" ]; then
  pass "a later hourly start in the same window carries on filling it from the place it reached, to the window's end"
else
  fail "a later hourly start forgets the window's series, or overfills it (exit $rc, calls $(lastcalls 4), $(subjects 4))"
fi

# A results tree in which a series after the first fell below the first
# series' spread: m4pro-92 at place 2 gives 90 tokens a second against 100
# and 102.
bad_tree() {
python3 -I - "$bench/results/series" "$1" <<'PY'
import json, os, sys
for series, started, out in (("m4pro-90", "2026-12-01T06:05:00Z", 100.0), ("m4pro-91", "2026-12-02T06:05:00Z", 102.0),
                             ("m4pro-92", "2026-12-02T07:30:00Z", float(sys.argv[2]))):
    d = os.path.join(sys.argv[1], series, "units", "q")
    os.makedirs(d, exist_ok=True)
    json.dump({"started": started}, open(os.path.join(d, "manifest.json"), "w"))
    json.dump({"min_seconds": 240.0, "levels": [{"concurrency": 8, "calls_per_min": 50.0, "out_tokens_per_s": out}]},
              open(os.path.join(d, "capacity.json"), "w"))
    open(os.path.join(d, "done"), "w").close()
PY
}
bad_tree 90
at 2026-12-10T06:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls)" = 10 ] && [ "$(lastcalls 1)" = "m4pro-8 " ] && [ "$(field action)" = held ] && [ "$(field plan)" = m4pro-9 ] \
   && [ "$(field one_series_a_window)" = window_check ] && field detail | grep -q '^one series a window is back: mac/window_check.py exit 1, .*: q out_tokens_per_s in m4pro-92 ' \
   && [ "$(cat "$bench/state/window-done" 2>/dev/null)" = "2026-12-10 1" ] && grep -q 'FAIL  q out_tokens_per_s in m4pro-92' "$bench"/logs/nightly-2026-12.log; then
  pass "window_check's exit 1 starts nothing after the first series, closes the window, and the log and status say one series a window is back"
else
  fail "a series after the first started though window_check failed, or the status does not say why (exit $rc)"
fi
at 2026-12-10T11:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls)" = 11 ] && [ "$(lastcalls 1)" = "m4pro-9 " ] && [ "$(field action)" = held ] \
   && [ "$(field one_series_a_window HEAD~1)" = window_check ] && [ "$(field action HEAD~1)" = run ]; then
  pass "one series a window holds in the next window while window_check still fails"
else
  fail "the next window filled again though window_check still fails (exit $rc)"
fi
bad_tree 101
at 2026-12-11T06:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls)" = 13 ] && [ "$(lastcalls 2)" = "m4pro-10 m4pro-11 " ] && [ "$(field action)" = wait ] \
   && [ "$(field plan)" = m4pro-12 ] && [ "$(field detail)" = 2999-01-01 ] && [ -z "$(field one_series_a_window)" ] \
   && [ ! -e "$bench/state/one-series-a-window" ] && grep -q 'passes again' "$bench"/logs/nightly-2026-12.log; then
  pass "once window_check passes again, two series fill the window and a plan not yet due waits, the status saying until when"
else
  fail "the window stays at one series after window_check passes, or a plan ran before its not_before (exit $rc)"
fi

# The window's first series, planned at 2:58:20 and first in the queue. At
# 08:05 it cannot end by 10:00: m4pro-20 opens the window in its place, and
# when that leaves a unit undone it is called incomplete, not whole. In the
# second window m4pro-21 fits and opens it.
moved="$work/moved"
cp -R "$bench/repo" "$moved" && repo0="$bench/repo"
printf '{"series": "m4pro-21", "queue_first": true, "planned_seconds": 10700, "units": [{"id": "a", "model": "long"}]}\n' >"$moved/mac/plans/m4pro-21.json"
printf '{"series": "m4pro-20", "units": [{"id": "a", "model": "short", "levels": [1, 2, 4, 8], "min_seconds": 240}]}\n' >"$moved/mac/plans/m4pro-20.json"
mv "$repo0" "$work/kept" && mv "$moved" "$repo0"
n0="$(calls)"
echo skip >"$work/stub-rc"
at 2026-12-14T08:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls)" = "$((n0 + 1))" ] && [ "$(lastcalls 1)" = "m4pro-20 " ] && [ "$(field action)" = incomplete ] && [ "$(field place)" = 1 ]; then
  pass "a first series that cannot end in its window is passed over for the next plan, and that one left incomplete reads as incomplete"
else
  fail "a first series starts where its window cannot hold it, or the plan run in its place reads as whole (exit $rc, $(lastcalls 1)$(field action))"
fi
echo 0 >"$work/stub-rc"; echo 175 >"$work/stub-min"
at 2026-12-14T11:05; rc=$?
if [ "$rc" = 0 ] && [ "$(sed -n "$((n0 + 2))p" "$work/calls")" = m4pro-21 ] && subjects 4 | grep -q '|window 2026-12-14 2: run m4pro-21 place 1|'; then
  pass "a first series that ends inside its window opens it"
else
  fail "a first series that fits its window does not run (exit $rc, $(lastcalls 2))"
fi
rm -f "$bench/results/series/m4pro-21/units/a/done"
mkdir -p "$bench/results/series/m4pro-20/units/a" && touch "$bench/results/series/m4pro-20/units/a/done"
n0="$(calls)"
at 2026-12-15T08:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls)" = "$n0" ] && [ "$(field action)" = full ] && [ "$(field plan)" = m4pro-21 ] && [ "$(field detail)" = "10700 s" ] \
   && [ "$(cat "$bench/state/window-done" 2>/dev/null)" = "2026-12-15 1" ]; then
  pass "with nothing else to run, a window too short for the plan closes and says so"
else
  fail "a window too short for its only plan runs it, stays open or does not say why (exit $rc, $(field action) $(field detail))"
fi
rm -f "$work/stub-min"
mv "$repo0" "$moved" && mv "$work/kept" "$repo0"

# A second bench for the night window, made as the first. m4pro-1 is a speed
# plan first in the queue, m4pro-2 and -3 behaviour plans of 3000 s planned,
# m4pro-4 one of 10400 s, m4pro-5 a speed plan, m4pro-6 a behaviour plan not
# before Sunday 3 January 2027, m4pro-7 a speed plan not before the Monday
# after. Its series-job stub also leaves each unit's manifest with its start.
b3="$work/bench3"
mkdir -p "$b3/repo/mac/plans" "$b3/repo/scripts" "$b3/stub"
cp "$ROOT/mac/nightly.sh" "$ROOT/mac/nightly.py" "$ROOT/mac/window_check.py" "$ROOT/mac/names_check.sh" "$b3/repo/mac/"
cp "$ROOT/scripts/private_check.py" "$b3/repo/scripts/"
speed() { printf '{"series": "m4pro-%d", %s"units": [{"id": "a", "model": "s%d", "levels": [1, 2, 4, 8], "min_seconds": 240}]}\n' "$1" "${2:-}" "$1" >"$b3/repo/mac/plans/m4pro-$1.json"; }
behave() { printf '{"series": "m4pro-%d", "planned_seconds": %d, %s"units": [{"id": "a", "model": "e%d", "evals": true}]}\n' "$1" "$2" "${3:-}" "$1" >"$b3/repo/mac/plans/m4pro-$1.json"; }
speed 1; behave 2 3000; behave 3 3000; behave 4 10400; speed 5
behave 6 3000 '"not_before": "2027-01-03", '; speed 7 '"not_before": "2027-01-04", '
git -C "$b3/repo" init -q && git -C "$b3/repo" add -A \
  && git -C "$b3/repo" -c user.name=t -c user.email=t@t.invalid commit -q -m plans
git init -q --bare "$work/remote3.git"
git clone -q "$work/remote3.git" "$b3/results" 2>/dev/null
git -C "$b3/results" -c user.name=t -c user.email=t@t.invalid commit -q --allow-empty -m start
git -C "$b3/results" push -q origin HEAD 2>/dev/null
cat >"$b3/stub/series-job.sh" <<EOF
#!/bin/bash
echo "\$1" >>"$work/calls3"
mkdir -p "$b3/results/series/\$1/units/a"
printf '{"started": "%sZ"}\n' "\$(cat "$clockf")" >"$b3/results/series/\$1/units/a/manifest.json"
python3 -I "$work/advance.py" "$clockf" "\$(( \$(cat "$work/stub-min" 2>/dev/null || echo 30) * 60 ))"
touch "$b3/results/series/\$1/units/a/done"
EOF
chmod +x "$b3/stub/series-job.sh"
at3() { printf '%s\n' "$1" >"$clockf"; env "${hours[@]}" TZ=Asia/Kathmandu BENCH="$b3" PY=python3 SERIES_JOB="$b3/stub/series-job.sh" NIGHTLY_SLEEP="$bench/stub/sleep" NIGHTLY_CLOCK="$clockf" NIGHTLY_NOW="$1" NIGHTLY_CHARGE=80 bash "$b3/repo/mac/nightly.sh"; }
calls3() { tr '\n' ' ' <"$work/calls3" 2>/dev/null; }
field3() { python3 -I -c 'import json,sys; print(json.loads(sys.argv[1]).get(sys.argv[2], ""))' "$(git -C "$work/remote3.git" show "${2:-HEAD}:status/nightly.json" 2>/dev/null)" "$1" 2>/dev/null; }
subjects3() { git -C "$work/remote3.git" log -"$1" --format=%s 2>/dev/null | tr '\n' '|'; }

for t in 2026-12-28T16:05 2026-12-28T22:05 2026-12-29T01:05; do at3 "$t"; done
if [ ! -e "$work/calls3" ] && [ ! -e "$b3/logs" ] && [ ! -e "$b3/state" ]; then
  pass "with no window3 file on the bench the night window stays shut: nothing runs or is written at 16:05, 22:05 or 01:05 UTC"
else
  fail "the night window opens with no window3 file on the bench"
fi
# A day window closed already, so that a start there only writes its log.
mkdir -p "$b3/state" && echo "2026-12-28 1" >"$b3/state/window-done"
for bad in 'sixteen 4' '16 4 9' '16 4 1 more' '16 24'; do
  printf '%s\n' "$bad" >"$b3/window3"; at3 2026-12-28T22:05
done
at3 2026-12-28T07:05
if [ ! -e "$work/calls3" ] \
   && grep -q 'window3 is not one line "FIRST LAST \[DAYS\]" of UTC hours and ISO weekdays: window 3 stays shut' "$b3/logs/nightly-2026-12.log" 2>/dev/null \
   && [ "$(grep -c 'window3 is not one line' "$b3/logs/nightly-2026-12.log")" = 1 ]; then
  pass "a window3 file that is not one line \"FIRST LAST [DAYS]\" keeps the night window shut, and the day window's log says so"
else
  fail "a malformed window3 file opens the night window, or no log says it is malformed"
fi

# "16 4": shut at 15:59. At 01:05 on 29 December, window 3 of 28 December,
# with mac/window_check.py failing on the day windows' series: m4pro-1 is
# passed over, m4pro-2 and -3 run back to back, and m4pro-4 (to 05:08:20)
# does not fit. 03:05 then belongs to the same window, closed.
printf '16 4\n' >"$b3/window3"
at3 2026-12-28T15:59
for s in 90:2026-12-01T06:05:00Z:100 91:2026-12-02T06:05:00Z:102 92:2026-12-02T07:30:00Z:90; do
  d="$b3/results/series/m4pro-${s%%:*}/units/q"; mkdir -p "$d"; touch "$d/done"
  printf '{"started": "%s"}\n' "$(cut -d: -f2-4 <<<"$s")" >"$d/manifest.json"
  printf '{"min_seconds": 240.0, "levels": [{"concurrency": 8, "calls_per_min": 50.0, "out_tokens_per_s": %s}]}\n' "${s##*:}" >"$d/capacity.json"
done
# A lock 13 hours old, as left by a start still filling the night window, is
# held; one 16 hours old was left by a start that was cut off, and is let go.
aged() { python3 -I -c 'import sys, time; print(time.strftime("%Y%m%d%H%M", time.localtime(time.time() - float(sys.argv[1]) * 3600)))' "$1"; }
mkdir -p "$b3/state/nightly.lock" && touch -t "$(aged 13)" "$b3/state/nightly.lock"
at3 2026-12-29T01:05
if [ ! -e "$work/calls3" ] && [ -d "$b3/state/nightly.lock" ] && grep -q 'another start is still running' "$b3/logs/nightly-2026-12.log"; then
  pass "a lock 13 hours old, as long as the night window, still stops a second start"
else
  fail "a lock younger than the night window is let go, so a second start can run in the pause between series"
fi
touch -t "$(aged 16)" "$b3/state/nightly.lock"
at3 2026-12-29T01:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls3)" = "m4pro-2 m4pro-3 " ] \
   && [ "$(subjects3 3)" = "window 2026-12-28 3: full m4pro-4 place 3|window 2026-12-28 3: run m4pro-3 place 2|window 2026-12-28 3: run m4pro-2 place 1|" ] \
   && [ "$(field3 window)" = 3 ] && [ "$(field3 date)" = 2026-12-28 ] && [ "$(field3 detail)" = "10400 s" ] && [ -z "$(field3 one_series_a_window)" ] \
   && [ ! -e "$b3/state/one-series-a-window" ] && [ "$(cat "$b3/state/window-done")" = "2026-12-28 3" ]; then
  pass "window 3 passes over a speed plan for the behaviour plans behind it, runs them back to back without window_check, and starts none that would end after 05:00 UTC"
else
  fail "window 3 runs a speed plan, holds to window_check, or starts a series that would end after 05:00 (exit $rc, calls $(calls3), $(subjects3 3))"
fi
at3 2026-12-29T03:05
if [ "$(calls3)" = "m4pro-2 m4pro-3 " ] && [ "$(field3 date)" = 2026-12-28 ]; then
  pass "a start at 01:05 UTC belongs to window 3 of the day before: its state, status and commit say 28 December, and 03:05 finds that window closed"
else
  fail "a start after midnight is dated by the new day, or runs again in a window already closed ($(calls3))"
fi
rm -rf "$b3/results/series/m4pro-9"[012]

# 22:05 on 29 December: m4pro-4, 10400 s planned, ends at 00:58:20 on the
# 30th, before 05:00 that day; then only speed plans and a plan not yet due.
at3 2026-12-29T22:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls3)" = "m4pro-2 m4pro-3 m4pro-4 " ] && subjects3 2 | grep -q '|window 2026-12-29 3: run m4pro-4 place 1|$' \
   && [ "$(field3 action)" = wait ] && [ "$(field3 plan)" = m4pro-6 ] && [ "$(field3 detail)" = 2027-01-03 ]; then
  pass "window 3 is held to 05:00 UTC the next day: a series begun at 22:05 that ends at 00:58 runs"
else
  fail "window 3 ends at 05:00 of the day it began, so an evening series that ends after midnight does not run (exit $rc, calls $(calls3))"
fi
# The plan not yet due leaves window 3 open: 01:05 asks again, the same
# answer, and pushes nothing.
before3="$(git -C "$work/remote3.git" rev-parse HEAD)"
at3 2026-12-30T01:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls3)" = "m4pro-2 m4pro-3 m4pro-4 " ] && [ "$(cat "$b3/state/window-done")" != "2026-12-29 3" ] \
   && [ "$(git -C "$work/remote3.git" rev-parse HEAD)" = "$before3" ] && [ -z "$(git -C "$b3/results" status --porcelain status)" ] \
   && [ "$(grep -c 'm4pro-6 is not due before 2027-01-03: the next hour of the night window asks again' "$b3/logs/nightly-2026-12.log")" = 2 ] \
   && grep -q 'the status is as pushed: not pushed again' "$b3/logs/nightly-2026-12.log"; then
  pass "in window 3 a plan not yet due does not close the window: the next hour asks again and pushes no status that says the same"
else
  fail "window 3 closes on a plan not yet due, or pushes the same status every hour (exit $rc, $(cat "$b3/state/window-done"))"
fi

# Sunday 3 January 2027: window 1 runs m4pro-1 (200 minutes, so nothing
# else fits), window 2 m4pro-5, and window 3 m4pro-6, after which only
# m4pro-7, a speed plan, is left.
echo 200 >"$work/stub-min"
at3 2027-01-03T07:05; at3 2027-01-03T12:05; at3 2027-01-03T20:05; rc=$?
rm -f "$work/stub-min"
if [ "$rc" = 0 ] && [ "$(calls3)" = "m4pro-2 m4pro-3 m4pro-4 m4pro-1 m4pro-5 m4pro-6 " ] \
   && subjects3 6 | grep -q '^window 2027-01-03 3: day m4pro-7 place 2|window 2027-01-03 3: run m4pro-6 place 1|window 2027-01-03 2: full m4pro-6 place 2|window 2027-01-03 2: run m4pro-5 place 1|window 2027-01-03 1: full m4pro-5 place 2|window 2027-01-03 1: run m4pro-1 place 1|$' \
   && [ "$(field3 window)" = 3 ] && grep -q 'every plan not yet done is for windows 1 and 2 only (a speed series, m4pro-7 first)' "$b3/logs/nightly-2027-01.log"; then
  pass "on Sunday windows 1, 2 and 3 all open, and window 3 closes when only a speed plan is left (day)"
else
  fail "a window stays shut on Sunday, or window 3 does not close when only speed plans are left (exit $rc, calls $(calls3), $(subjects3 6))"
fi

# m4pro-8, a behaviour plan whose model has no file in its models_dir: at
# 20:05 on Monday it is passed over and the status names the model, and the
# window stays open; 21:05 pushes nothing new, and once the file is there
# 22:05 runs it.
mkdir -p "$work/models3"
behave 8 3000 "\"models_dir\": \"$work/models3\", "
at3 2027-01-04T20:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls3)" = "m4pro-2 m4pro-3 m4pro-4 m4pro-1 m4pro-5 m4pro-6 " ] && [ "$(field3 action)" = missing ] \
   && [ "$(field3 plan)" = m4pro-8 ] && [ "$(field3 detail)" = "model e8 has no file" ] && [ "$(cat "$b3/state/window-done")" != "2027-01-04 3" ] \
   && grep -q '^m4pro-8 is passed over: the file of model e8 is not in its models_dir$' "$b3/logs/nightly-2027-01.log"; then
  pass "a plan whose model file is not on the bench is passed over without failing, the log names it, and with nothing else to run the status says which model is missing"
else
  fail "a plan whose model file is missing is run, fails the window, or is not named in the log and status (exit $rc, calls $(calls3), $(field3 action) $(field3 detail))"
fi
before3="$(git -C "$work/remote3.git" rev-parse HEAD)"
at3 2027-01-04T21:05
if [ "$(git -C "$work/remote3.git" rev-parse HEAD)" = "$before3" ] && [ "$(cat "$b3/state/window-done")" != "2027-01-04 3" ]; then
  pass "in window 3 a missing model file leaves the window open, and the next hour pushes no status that says the same"
else
  fail "window 3 closes on a missing model file, or pushes the same status every hour"
fi
touch "$work/models3/e8.gguf"
at3 2027-01-04T22:05
if [ "$(calls3)" = "m4pro-2 m4pro-3 m4pro-4 m4pro-1 m4pro-5 m4pro-6 m4pro-8 " ] && subjects3 2 | grep -q '|window 2027-01-04 3: run m4pro-8 place 1|$'; then
  pass "once its model file is on the bench, the plan passed over runs in the same night"
else
  fail "a plan passed over for a missing model file stays passed over once the file is there ($(calls3))"
fi

# Tuesday's night window at 03:05: m4pro-9 runs first, 30 minutes. m4pro-10
# says 10800 s and could not end by 05:00, but its repeat m4pro-11 took 30
# minutes, so it is given 2760 s and runs second.
behave 9 3000
for n in 10 11; do
  printf '{"series": "m4pro-%d", "planned_seconds": 10800, "units": [{"id": "a", "model": "twin", "evals": true}]}\n' "$n" >"$b3/repo/mac/plans/m4pro-$n.json"
done
mkdir -p "$b3/results/series/m4pro-11/units/a" && touch "$b3/results/series/m4pro-11/units/a/done"
printf '{"started": "2027-01-02T10:00:00Z", "ended": "2027-01-02T10:30:00Z"}\n' >"$b3/results/series/m4pro-11/units/a/manifest.json"
n0="$(calls3 | wc -w)"
at3 2027-01-06T03:05; rc=$?
if [ "$rc" = 0 ] && [ "$(calls3 | cut -d' ' -f"$((n0 + 1))-")" = "m4pro-9 m4pro-10 " ] \
   && subjects3 3 | grep -q '|window 2027-01-05 3: run m4pro-10 place 2|window 2027-01-05 3: run m4pro-9 place 1|$'; then
  pass "a later series of the window is held to the time its repeat took too, not to its planned length"
else
  fail "the job holds a later series to its planned length though its repeat says how long it takes (exit $rc, $(calls3), $(subjects3 3))"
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
      and (default("WINDOW_DAY"), default("WINDOW_FIRST"), default("WINDOW_LAST")) == ("1234567", "6", "10")
      and (default("WINDOW2_FIRST"), default("WINDOW2_LAST"), default("MIN_CHARGE")) == ("11", "15", "75")
      and default("COOL_MIN") == "5"
      and p.get("RunAtLoad") is False and "ProcessType" not in p and "KeepAlive" not in p
      and all(v.startswith("/Users/Shared/bench/") for k, v in p.items() if k.endswith("Path")))
sys.exit(0 if ok else 1)
PY2
then
  pass "the LaunchAgent starts the job hourly, the windows are every day 06 to 10 and 11 to 15 UTC with a 75 % floor and a 5-minute pause, at normal priority, not at load"
else
  fail "the LaunchAgent names a local hour, starts at load, keeps the job alive or lowers its priority, or the window, the floor or the pause moved"
fi

exit "$failed"
