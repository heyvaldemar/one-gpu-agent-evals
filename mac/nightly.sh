#!/bin/bash
# mac/nightly.sh - the Mac's series in its windows, started every hour
# by launchd (mac/launchd/local.one-gpu-agent-evals.nightly.plist) with no
# session watching it. Inside a window it fills the window with series, back
# to back: the first plan in mac/plans not yet done whole that may run today
# (mac/nightly.py pick), through mac/series-job.sh, which measures, checks
# and pushes it as before; then a pause and the next. After each series, and
# when the window stops, it leaves status/nightly.json in the results clone,
# the outcome in UTC with the series' place in the window, and pushes that
# too, under the same author and after the same checks.
#
# The windows are in UTC, so nothing here or in the plist knows the Mac's own
# zone: every day (WINDOW_DAY, ISO weekdays as digits; the benchmark's local
# leg has no job on this Mac), a start from 06:00 to 10:59 UTC (WINDOW_FIRST,
# WINDOW_LAST) and a second from 11:00 to 15:59 UTC (WINDOW2_FIRST,
# WINDOW2_LAST; WINDOW2_FIRST set empty shuts it). A third, the night's, runs
# only behaviour series (plans whose every unit says "evals": true, measured
# by attempts: what the model did, not how fast) and crosses midnight, from
# 16:00 to 04:59 UTC as the owner freed it; speed series stay in the first
# two. It is shut until the bench holds the file $BENCH/window3, placed there
# by hand on the owner's word and in no repository: one line "FIRST LAST" of
# UTC hours, "16 4", and as a third field its days (as WINDOW_DAY, by the day
# the window starts: a Saturday's runs to Sunday 04:59; every day when left
# out). WINDOW3_FIRST, WINDOW3_LAST and WINDOW3_DAY override the file; a file
# that is not such a line keeps the window shut and says so in the log of the
# day windows. Its date, for the state, the log and the status, is the day it
# began, so 01:00 UTC on 29 December is window 3 of 28 December. Outside the
# windows the hourly start returns at once and writes nothing, so a start
# launchd makes up for on waking does nothing. The Mac is its owner's working
# machine by day, so also:
#   - the first series of a window may start in any hour of it, unless its
#     plan says how long it takes (planned_seconds): such a plan runs only if
#     it ends by the window's end, in any place, and is passed over for the
#     next one when it does not. In the night window every plan says its
#     length, so every series there, the first included, is to end by 05:00
#     UTC. Once a repeat of the plan is done whole, the window has to hold
#     one and a half times what the longest repeat took, and not the whole
#     planned length (mac/nightly.py length). planned_seconds and the
#     runner's own deadlines still say when a series is stopped, so one that
#     runs far slower than its repeats may end after its window: the next
#     window's first start then finds it running and tries again an hour
#     later.
#     After a series ends whole (exit 0, and pick no longer offers it) the job pauses
#     COOL_MIN minutes (5 by default), picks again, and starts the next plan
#     only if its planned length (mac/nightly.py length) ends by the window's
#     end, 11:00 or 16:00 UTC, or 05:00 UTC the next day. Up to an hour of
#     continuous load showed no loss to heat (ADR 5, 28 December 2026); the
#     pause is about three times the longest gap between units, and
#     mac/window_check.py decides whether it is enough;
#   - before any series in place 2 or more of a day window,
#     mac/window_check.py holds every later series' top level against the
#     series that opened their days. On a failure the job starts nothing
#     more in that window and goes back to one series a window, in the log
#     and in the status, until the check passes again
#     (state/one-series-a-window). The night window runs no speed series,
#     whose figures the check compares, so it neither asks the check nor
#     keeps to its hold;
#   - $BENCH/state keeps the window's count of whole series (window-filled),
#     so a later hourly start in the same window carries on filling it, and
#     its end (window-done): nothing may run, the next plan does not fit, or
#     the check failed. A series that failed (the Mac was busy, on battery, a
#     VM beside it) or exited 0 with a unit not done is tried again the next
#     hour of the same window. In the night window, which lasts 13 hours, a
#     plan not yet due (wait) or a model file not there (missing) does not
#     end it: a repeat may come free at 00:00 UTC and a file may arrive, so
#     the next hour asks again, and the status is pushed only when it says
#     something the last pushed one did not;
#   - a series starts only with the battery at MIN_CHARGE percent or more
#     (75 by default; a Mac with no battery has no floor), checked before
#     every series. A 65 W adapter cannot carry the larger models, so the
#     battery gives the rest during a unit (every manifest says so); the
#     floor makes the second window start from the charge the first starts
#     from, with no hour kept free between them to recharge. The hour from
#     05:00 is kept free: the night window may have loaded the Mac for 13
#     hours, and the day's first series is what the others are held to;
#     nobody has measured how long the Mac takes to cool (ADR 5).
#     Below it the job stops without closing the window and the next hour
#     tries again, charging meanwhile;
#   - no window runs a plan whose units are another plan's, unit for unit,
#     on a day that plan was measured (mac/nightly.py pick passes it over for
#     a later plan): the series of one plan stay on different days. The night
#     window dates a start by the window it fell in, so a twin begun at 01:00
#     UTC in window 3 of 28 December keeps its repeat out of that window and
#     out of 29 December's day windows, and lets it run in window 3 of 29;
#   - a plan whose model file is not in its models_dir is passed over for
#     the next, and the log names it: the runner would refuse it every hour.
#     With nothing else to run a day window closes, and the status says which
#     model is missing (missing);
#   - none while another runs (a lock, and either runner running). A
#     lock older than 15 hours is let go: longer than the longest window
#     (13 hours, the night's), so a lock is never taken from a start still
#     filling its window;
#   - the runner still asks before every unit for mains power, Low Power Mode
#     off, a quiet machine and no virtual machine beside it, so a model never
#     shares the GPU's memory with colima;
#   - it never updates the repository: what runs is the commit the bench's
#     repository is at, moved only by hand. A new plan arrives that way.
# It is a LaunchAgent, so it runs only while its user is logged in: after a
# restart FileVault waits for the password, nothing is loaded until then,
# and the window passes without a word.
set -uo pipefail
BENCH="${BENCH:-/Users/Shared/bench}"
REPO="$BENCH/repo"
RESULTS="$BENCH/results"
PY="${PY:-$BENCH/python313/bin/python3}"
SERIES_JOB="${SERIES_JOB:-$REPO/mac/series-job.sh}"
WINDOW_DAY="${WINDOW_DAY:-1234567}"
WINDOW_FIRST="${WINDOW_FIRST:-6}"
WINDOW_LAST="${WINDOW_LAST:-10}"
WINDOW2_FIRST="${WINDOW2_FIRST-11}"
WINDOW2_LAST="${WINDOW2_LAST:-15}"
# The night window: shut unless $BENCH/window3 opens it (the header).
w3_first="" w3_last="" w3_day=1234567 w3_bad=""
if [ -e "$BENCH/window3" ]; then
  a="" b="" c="" more=""
  { read -r a b c more <"$BENCH/window3"; } 2>/dev/null
  hour='^([01]?[0-9]|2[0-3])$'
  if [[ "$a" =~ $hour ]] && [[ "$b" =~ $hour ]] && [[ "$c" =~ ^[1-7]*$ ]] && [ -z "$more" ]; then
    w3_first="$a" w3_last="$b"; [ -z "$c" ] || w3_day="$c"
  else
    w3_bad=1
  fi
fi
WINDOW3_FIRST="${WINDOW3_FIRST-$w3_first}"
WINDOW3_LAST="${WINDOW3_LAST-$w3_last}"
WINDOW3_DAY="${WINDOW3_DAY:-$w3_day}"
MIN_CHARGE="${MIN_CHARGE:-75}"
COOL_MIN="${COOL_MIN:-5}"
# The pause between series; the test hands in a stub.
NIGHTLY_SLEEP="${NIGHTLY_SLEEP:-sleep}"
[ -d "$BENCH" ] || exit 0
now="${NIGHTLY_NOW:-$(date -u +%Y-%m-%dT%H:%M)}"
if "$PY" -I "$REPO/mac/nightly.py" inside "$now" "$WINDOW_DAY" "$WINDOW_FIRST" "$WINDOW_LAST"; then
  slot=1; last="$WINDOW_LAST"; first="$WINDOW_FIRST"
elif "$PY" -I "$REPO/mac/nightly.py" inside "$now" "$WINDOW_DAY" "$WINDOW2_FIRST" "$WINDOW2_LAST"; then
  slot=2; last="$WINDOW2_LAST"; first="$WINDOW2_FIRST"
elif "$PY" -I "$REPO/mac/nightly.py" inside "$now" "$WINDOW3_DAY" "$WINDOW3_FIRST" "$WINDOW3_LAST"; then
  slot=3; last="$WINDOW3_LAST"; first="$WINDOW3_FIRST"
else
  exit 0
fi
# Behaviour series only in the night window; any plan in the day windows.
kind=any
[ "$slot" != 3 ] || kind=evals
# The window is dated by the day it began: after midnight, the day before.
today="$("$PY" -I "$REPO/mac/nightly.py" began "$now" "$first" "$last")" || exit 0
mark="$today $slot"
mkdir -p "$BENCH/logs" "$BENCH/state" || exit 0
exec >>"$BENCH/logs/nightly-${today%-*}.log" 2>&1
say() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
[ -z "$w3_bad" ] || say "$BENCH/window3 is not one line \"FIRST LAST [DAYS]\" of UTC hours and ISO weekdays: window 3 stays shut"
# The time after the start, for the fit check: the clock in UTC, or the
# file the test keeps (NIGHTLY_CLOCK).
clock() { if [ -n "${NIGHTLY_CLOCK:-}" ]; then cat "$NIGHTLY_CLOCK"; else date -u +%Y-%m-%dT%H:%M:%S; fi; }
case "$COOL_MIN" in ''|*[!0-9]*) say "COOL_MIN is not a number of minutes: 5 instead"; COOL_MIN=5 ;; esac

window="$BENCH/state/window-done"
if [ "$(cat "$window" 2>/dev/null)" = "$mark" ]; then exit 0; fi
lock="$BENCH/state/nightly.lock"
# A lock left by a start that was cut off (a restart mid-series) is let go
# after fifteen hours: the night window holds one start for up to 13 hours,
# series back to back, and in the pause between two of them no run_series.py
# is running to stop a second start, only this lock.
find "$lock" -maxdepth 0 -type d -mmin +900 -exec rmdir {} \; 2>/dev/null
mkdir "$lock" 2>/dev/null || { say "another start is still running: not running"; exit 0; }
trap 'rmdir "$lock" 2>/dev/null' EXIT
if pgrep -f "mac/run_(series|long_context|long_context_granite).py" >/dev/null 2>&1; then
  say "a series is already running: not running"; exit 0
fi

# The series this window has run whole, as "DATE WINDOW COUNT"; another
# window's line counts as none.
filled="$BENCH/state/window-filled"
fd="" fs="" count=""
{ read -r fd fs count _ <"$filled"; } 2>/dev/null
if [ "$fd $fs" != "$mark" ] || ! [[ "$count" =~ ^[0-9]+$ ]]; then count=0; fi
# Present while mac/window_check.py has failed and not passed since: one
# series a window.
held="$BENCH/state/one-series-a-window"

commit_id="$(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo unknown)"

# The outcome where it can be read without this Mac: the results clone,
# under the runner's author, held to the same checks as a series.
push_status() {
  [ -n "$(git -C "$RESULTS" rev-parse --show-toplevel 2>/dev/null)" ] \
    && [ "$(git -C "$RESULTS" rev-parse --show-toplevel)" = "$(cd "$RESULTS" && pwd -P)" ] || {
    say "$RESULTS is not a clone of the results repository: no status pushed"; return 1; }
  local rule=""
  [ ! -e "$held" ] || rule=window_check
  "$PY" -I "$REPO/mac/nightly.py" status "$RESULTS/status/nightly.json" \
    "date=$today" "window=$slot" "action=$action" "plan=${name:-}" "detail=${extra:-}" "series_job_exit=$rc" \
    "place=$place" "filled=$count" "one_series_a_window=$rule" "repo=$commit_id" \
    || { say "status not written"; return 1; }
  # An answer the night window asks again every hour (wait, missing) is
  # pushed only when it says something the last pushed status did not.
  if [ -n "$asks_again" ] && git -C "$RESULTS" show '@{upstream}:status/nightly.json' >"$BENCH/state/status-pushed.json" 2>/dev/null \
     && "$PY" -I "$REPO/mac/nightly.py" same "$RESULTS/status/nightly.json" "$BENCH/state/status-pushed.json"; then
    cp "$BENCH/state/status-pushed.json" "$RESULTS/status/nightly.json"
    say "the status is as pushed: not pushed again"; return 0
  fi
  if ! "$PY" -I "$REPO/scripts/private_check.py" "$RESULTS/status" >/dev/null; then
    say "the private check found something in the status: not pushed"; return 1
  fi
  if ! found="$("$REPO/mac/names_check.sh" "$RESULTS/status" "$(id -un)" "$(hostname -s)" \
       "$(scutil --get LocalHostName 2>/dev/null)" "$(scutil --get ComputerName 2>/dev/null)")"; then
    say "the status $found: not pushed"; return 1
  fi
  git -C "$RESULTS" add status/nightly.json || { say "git add failed: status not pushed"; return 1; }
  if ! git -C "$RESULTS" diff --cached --quiet; then
    TZ=UTC git -C "$RESULTS" -c user.name="m4pro-runner" -c user.email="m4pro-runner@users.noreply.invalid" \
      commit -q -m "window $today $slot: $action ${name:-} place $place" || { say "status commit failed"; return 1; }
  fi
  if git -C "$RESULTS" push -q; then say "status pushed"; else say "status push failed"; return 1; fi
}

last_rc=""
status_ok=1
asks_again=""
while :; do
  rc=""
  place=$((count + 1))
  # One time for this pick and for the one that asks, after the series, if it
  # is whole: the same plans are passed over in both.
  picked="$(clock)"
  read -r action name extra <<<"$("$PY" -I "$REPO/mac/nightly.py" pick "$REPO/mac/plans" "$RESULTS/series" "$today" "$picked" "$last" "$first" "$kind")"
  case "$action" in
    run) ;;
    wait) if [ "$slot" = 3 ]; then
        # A repeat may come free at 00:00 UTC: the night window asks again.
        say "next plan $name is not due before $extra: the next hour of the night window asks again"; asks_again=1
      else
        say "next plan $name is not due before $extra: nothing more in this window"; echo "$mark" >"$window"
      fi ;;
    full) say "$name takes $extra s and does not end in this window, and no other plan may run: nothing more in this window"
      extra="$extra s"; echo "$mark" >"$window" ;;
    day) say "every plan not yet done is for windows 1 and 2 only (a speed series, $name first): nothing more in this window"
      echo "$mark" >"$window" ;;
    missing) extra="model $extra has no file"
      if [ "$slot" = 3 ]; then
        # The file may arrive in the night: the next hour asks again.
        say "$name is passed over, $extra on the bench, and no other plan may run: the next hour of the night window asks again"; asks_again=1
      else
        say "$name is passed over, $extra on the bench, and no other plan may run: nothing more in this window"; echo "$mark" >"$window"
      fi ;;
    empty) say "every plan is done: nothing more in this window, the queue needs a plan"; echo "$mark" >"$window" ;;
    *) say "cannot pick a plan ($action $name): nothing more in this window"; action=bad; echo "$mark" >"$window" ;;
  esac
  if [ "$action" != run ]; then push_status || status_ok=0; break; fi

  if [ "$place" -ge 2 ]; then
    # A series after the first starts only if it ends inside the window.
    length="$("$PY" -I "$REPO/mac/nightly.py" length "$REPO/mac/plans/$name.json" "$RESULTS/series" 2>/dev/null)"
    if ! ends="$("$PY" -I "$REPO/mac/nightly.py" fits "$(clock)" "$length" "$last" "$first" "$today")"; then
      action=full; extra="$length s: $ends"
      say "$name, $length s planned, does not fit: $ends; the window is full after $count series"
      echo "$mark" >"$window"; push_status || status_ok=0; break
    fi
  fi
  if [ "$place" -ge 2 ] && [ "$slot" != 3 ]; then
    # And in a day window only while the series after the first hold up
    # against those that opened their days; otherwise one series a window
    # again. The night window runs no speed series, which the check compares.
    checked="$("$PY" -I "$REPO/mac/window_check.py" "$RESULTS/series")"
    check_rc=$?
    printf '%s\n' "$checked"
    if [ "$check_rc" = 0 ]; then
      if [ -e "$held" ]; then rm -f "$held"; say "mac/window_check.py passes again: windows are filled again"; fi
    else
      [ -e "$held" ] || echo "$mark" >"$held"
      action=held
      # The status names the unit and its numbers, so the day it happens
      # can be read without the Mac's log.
      worst="$(grep -m1 '^FAIL  ' <<<"$checked" | cut -c7- | cut -c1-400)"
      extra="one series a window is back: mac/window_check.py exit $check_rc, a later series below the first series' median by more than the threshold: ${worst:-no FAIL line}"
      say "$name is not started: $extra; it stays so until the check passes"
      echo "$mark" >"$window"; push_status || status_ok=0; break
    fi
  fi

  # The battery's charge in percent, empty on a Mac with no battery.
  charge="${NIGHTLY_CHARGE-$(pmset -g batt 2>/dev/null | grep -Eo '[0-9]+%' | head -1 | tr -d %)}"
  if [ -n "$charge" ] && [ "$charge" -lt "$MIN_CHARGE" ]; then
    action=charging; extra="battery $charge% below $MIN_CHARGE%"
    say "$name waits: the battery is at $charge%, below $MIN_CHARGE%; the next hour of the window tries again"
    push_status || status_ok=0; break
  fi

  say "running $name at $commit_id ($extra more plans not done after it), place $place in window $slot"
  "$SERIES_JOB" "$name"
  rc=$?
  last_rc=$rc
  say "series-job $name exit $rc"
  if [ "$rc" != 0 ]; then push_status || status_ok=0; break; fi
  # Exit 0 is not a whole series: a unit the runner skipped because the
  # Mac never grew quiet is not a failure to it. The series counts only
  # when the queue no longer offers this plan, so the next hour tries the
  # units still missing.
  read -r again aname _ <<<"$("$PY" -I "$REPO/mac/nightly.py" pick "$REPO/mac/plans" "$RESULTS/series" "$today" "$picked" "$last" "$first" "$kind")"
  if [ "$again" = run ] && [ "$aname" = "$name" ]; then
    action=incomplete; say "$name is not whole after exit 0: the next hour of the window tries again"
    push_status || status_ok=0; break
  fi
  count=$((count + 1))
  echo "$mark $count" >"$filled"
  push_status || { status_ok=0; break; }
  # Up to an hour of continuous load showed no loss to heat (ADR 5): the
  # pause is a margin, about three times the longest gap between units.
  say "pausing $COOL_MIN minutes before the next plan"
  "$NIGHTLY_SLEEP" "$((COOL_MIN * 60))"
done

[ "$status_ok" = 1 ] || exit 1
[ -z "$last_rc" ] || exit "$last_rc"
exit 0
