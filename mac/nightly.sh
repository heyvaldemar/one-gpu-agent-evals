#!/bin/bash
# mac/nightly.sh - the Mac's series by night, started by launchd
# (mac/launchd/local.one-gpu-agent-evals.nightly.plist) with no session
# watching it. Each night it runs at most one series: the first plan in
# mac/plans not yet done whole and due (mac/nightly.py pick), through
# mac/series-job.sh, which measures, checks and pushes it as before. Then it
# leaves status/nightly.json in the results clone, the night's outcome in UTC,
# and pushes that too, under the same author and after the same checks.
#
# The Mac is its owner's working machine by day, so:
#   - it starts only between NIGHT_FIRST and NIGHT_LAST o'clock, the Mac's own
#     hours (1 and 4 by default). launchd starts a job it missed while the Mac
#     slept as soon as the Mac wakes, which would be the morning: this refuses
#     it, and that night is skipped;
#   - one series a night, and none while another runs (a lock, and any
#     run_series.py already running);
#   - the runner still asks before every unit for mains power, Low Power Mode
#     off, a quiet machine and no virtual machine beside it, so a model never
#     shares the GPU's memory with colima;
#   - it never updates the repository: what runs is the commit the bench's
#     repository is at, moved only by hand. A new plan arrives that way.
# It is a LaunchAgent, so it runs only while its user is logged in: after a
# restart FileVault waits for the password, nothing is loaded until then,
# and the night passes without a word.
set -uo pipefail
BENCH="${BENCH:-/Users/Shared/bench}"
REPO="$BENCH/repo"
RESULTS="$BENCH/results"
PY="${PY:-$BENCH/python313/bin/python3}"
SERIES_JOB="${SERIES_JOB:-$REPO/mac/series-job.sh}"
NIGHT_FIRST="${NIGHT_FIRST:-1}"
NIGHT_LAST="${NIGHT_LAST:-4}"
[ -d "$BENCH" ] || exit 0
mkdir -p "$BENCH/logs" "$BENCH/state" || exit 0
exec >>"$BENCH/logs/nightly-$(date -u +%Y-%m).log" 2>&1
say() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }

hour="${NIGHTLY_HOUR:-$(date +%H)}"
hour=$((10#$hour))
if [ "$hour" -lt "$NIGHT_FIRST" ] || [ "$hour" -gt "$NIGHT_LAST" ]; then
  say "outside the night's hours: not running"; exit 0
fi
lock="$BENCH/state/nightly.lock"
# A lock left by a night that was cut off (a restart mid-series) is let go
# after twelve hours.
find "$lock" -maxdepth 0 -type d -mmin +720 -exec rmdir {} \; 2>/dev/null
mkdir "$lock" 2>/dev/null || { say "another night is still running: not running"; exit 0; }
trap 'rmdir "$lock" 2>/dev/null' EXIT
if pgrep -f "mac/run_series.py" >/dev/null 2>&1; then
  say "a series is already running: not running"; exit 0
fi

commit_id="$(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo unknown)"
today="$(date -u +%Y-%m-%d)"
read -r action name extra <<<"$("$PY" -I "$REPO/mac/nightly.py" pick "$REPO/mac/plans" "$RESULTS/series" "$today")"
rc=""
case "$action" in
  run)
    say "running $name at $commit_id ($extra more plans not done after it)"
    "$SERIES_JOB" "$name"
    rc=$?
    say "series-job $name exit $rc" ;;
  wait) say "next plan $name is not due before $extra: nothing tonight" ;;
  empty) say "every plan is done: nothing tonight, the queue needs a plan" ;;
  *) say "cannot pick a plan ($action $name): nothing tonight"; action=bad ;;
esac

# The night's outcome where it can be read without this Mac: the results
# clone, under the runner's author, held to the same checks as a series.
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
    commit -q -m "nightly $today: $action ${name:-}" || { say "status commit failed"; exit 1; }
fi
if git -C "$RESULTS" push -q; then say "status pushed"; else say "status push failed"; exit 1; fi
[ -z "$rc" ] || exit "$rc"
exit 0
