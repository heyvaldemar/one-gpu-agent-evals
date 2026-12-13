#!/bin/bash
# mac/nightly.sh - the Mac's series in its morning window, started every hour
# by launchd (mac/launchd/local.one-gpu-agent-evals.nightly.plist) with no
# session watching it. Inside the window it runs at most one series: the
# first plan in mac/plans not yet done whole and due (mac/nightly.py pick),
# through mac/series-job.sh, which measures, checks and pushes it as before.
# Then it leaves status/nightly.json in the results clone, the outcome in UTC,
# and pushes that too, under the same author and after the same checks.
#
# The window is in UTC, so nothing here or in the plist knows the Mac's own
# zone: Monday to Saturday, a start from 06:00 to 09:59 UTC by default
# (WINDOW_DAY, ISO weekdays as digits; Sunday is the benchmark leg's;
# WINDOW_FIRST, WINDOW_LAST). Outside it the hourly start returns at once and
# writes nothing, so a start launchd makes up for on waking does nothing.
# The Mac is its owner's working machine by day, so also:
#   - one series a window: once a series has finished, or the queue had
#     nothing due, the later hours of that window do nothing; a series that
#     failed (the Mac was busy, on battery, a VM beside it) is tried again
#     the next hour of the same window;
#   - none while another runs (a lock, and any run_series.py running);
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
WINDOW_DAY="${WINDOW_DAY:-123456}"
WINDOW_FIRST="${WINDOW_FIRST:-6}"
WINDOW_LAST="${WINDOW_LAST:-9}"
[ -d "$BENCH" ] || exit 0
now="${NIGHTLY_NOW:-$(date -u +%Y-%m-%dT%H:%M)}"
"$PY" -I "$REPO/mac/nightly.py" inside "$now" "$WINDOW_DAY" "$WINDOW_FIRST" "$WINDOW_LAST" || exit 0
today="${now%%T*}"
mkdir -p "$BENCH/logs" "$BENCH/state" || exit 0
exec >>"$BENCH/logs/nightly-${today%-*}.log" 2>&1
say() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }

window="$BENCH/state/window-done"
if [ "$(cat "$window" 2>/dev/null)" = "$today" ]; then exit 0; fi
lock="$BENCH/state/nightly.lock"
# A lock left by a start that was cut off (a restart mid-series) is let go
# after twelve hours.
find "$lock" -maxdepth 0 -type d -mmin +720 -exec rmdir {} \; 2>/dev/null
mkdir "$lock" 2>/dev/null || { say "another start is still running: not running"; exit 0; }
trap 'rmdir "$lock" 2>/dev/null' EXIT
if pgrep -f "mac/run_series.py" >/dev/null 2>&1; then
  say "a series is already running: not running"; exit 0
fi

commit_id="$(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo unknown)"
read -r action name extra <<<"$("$PY" -I "$REPO/mac/nightly.py" pick "$REPO/mac/plans" "$RESULTS/series" "$today")"
rc=""
case "$action" in
  run)
    say "running $name at $commit_id ($extra more plans not done after it)"
    "$SERIES_JOB" "$name"
    rc=$?
    say "series-job $name exit $rc"
    # Exit 0 is not a whole series: a unit the runner skipped because the
    # Mac never grew quiet is not a failure to it. The window closes only
    # when the queue no longer offers this plan, so the next hour tries the
    # units still missing.
    if [ "$rc" = 0 ]; then
      read -r again aname _ <<<"$("$PY" -I "$REPO/mac/nightly.py" pick "$REPO/mac/plans" "$RESULTS/series" "$today")"
      if [ "$again" = run ] && [ "$aname" = "$name" ]; then
        action=incomplete; say "$name is not whole after exit 0: the next hour of the window tries again"
      else
        echo "$today" >"$window"
      fi
    fi ;;
  wait) say "next plan $name is not due before $extra: nothing in this window"; echo "$today" >"$window" ;;
  empty) say "every plan is done: nothing in this window, the queue needs a plan"; echo "$today" >"$window" ;;
  *) say "cannot pick a plan ($action $name): nothing in this window"; action=bad; echo "$today" >"$window" ;;
esac

# The outcome where it can be read without this Mac: the results clone,
# under the runner's author, held to the same checks as a series.
[ -n "$(git -C "$RESULTS" rev-parse --show-toplevel 2>/dev/null)" ] \
  && [ "$(git -C "$RESULTS" rev-parse --show-toplevel)" = "$(cd "$RESULTS" && pwd -P)" ] || {
  say "$RESULTS is not a clone of the results repository: no status pushed"; exit 1; }
"$PY" -I "$REPO/mac/nightly.py" status "$RESULTS/status/nightly.json" \
  "date=$today" "action=$action" "plan=${name:-}" "detail=${extra:-}" "series_job_exit=$rc" "repo=$commit_id" \
  || { say "status not written"; exit 1; }
if ! "$PY" -I "$REPO/scripts/private_check.py" "$RESULTS/status" >/dev/null; then
  say "the private check found something in the status: not pushed"; exit 1
fi
if ! found="$("$REPO/mac/names_check.sh" "$RESULTS/status" "$(id -un)" "$(hostname -s)" \
     "$(scutil --get LocalHostName 2>/dev/null)" "$(scutil --get ComputerName 2>/dev/null)")"; then
  say "the status $found: not pushed"; exit 1
fi
git -C "$RESULTS" add status/nightly.json || { say "git add failed: status not pushed"; exit 1; }
if ! git -C "$RESULTS" diff --cached --quiet; then
  TZ=UTC git -C "$RESULTS" -c user.name="m4pro-runner" -c user.email="m4pro-runner@users.noreply.invalid" \
    commit -q -m "window $today: $action ${name:-}" || { say "status commit failed"; exit 1; }
fi
if git -C "$RESULTS" push -q; then say "status pushed"; else say "status push failed"; exit 1; fi
[ -z "$rc" ] || exit "$rc"
exit 0
