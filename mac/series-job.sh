#!/bin/bash
# series-job.sh PLAN - one Mac series, from launchd, start to finish, with no
# session watching it (ADR 5): the runner on mac/plans/PLAN.json into
# /Users/Shared/bench/out/PLAN, then the series copied into the results
# clone, checked and pushed. Resumable like the runner: a job started again
# measures only what is not done.
#
# Before the push, every file of the series is held to scripts/private_check.py
# and to this Mac's own names (its host names, its computer name, the user
# running it), read here at run time and never written down. A series that
# holds one is not pushed, and the job's log says which file, never the text.
set -uo pipefail
plan="${1:?usage: series-job.sh PLAN}"
BENCH=/Users/Shared/bench
REPO="$BENCH/repo"
PY="$BENCH/python313/bin/python3"
OUT="$BENCH/out/$plan"
RESULTS="$BENCH/results"
mkdir -p "$BENCH/logs" "$BENCH/out"
log="$BENCH/logs/$plan-$(date -u +%Y%m%dT%H%M%SZ).log"
exec >>"$log" 2>&1
say() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }

say "series $plan: repository $(git -C "$REPO" rev-parse HEAD), $(git -C "$REPO" status --porcelain | wc -l | tr -d ' ') local changes"
[ -z "$(git -C "$REPO" status --porcelain)" ] || { say "the repository has local changes: not running"; exit 1; }
[ -f "$REPO/mac/plans/$plan.json" ] || { say "no plan mac/plans/$plan.json at this commit"; exit 1; }
runner="$("$PY" -I "$REPO/mac/nightly.py" runner "$REPO/mac/plans/$plan.json")" || { say "$plan: $runner: not running"; exit 1; }
# The results clone is asked first, so a missing one is named as such: the
# series is still measured into $OUT, and nothing is pushed.
clone=1
[ "$(git -C "$RESULTS" rev-parse --show-toplevel 2>/dev/null)" = "$RESULTS" ] || {
  clone=0; say "$RESULTS is not a clone of the results repository: the series stays in $OUT, nothing is pushed"; }
# The machine stays awake and on its clocks for the whole series.
caffeinate -i -s "$PY" -I "$REPO/$runner" "$REPO/mac/plans/$plan.json" "$OUT"
rc=$?
say "runner exit $rc"
[ "$clone" = 1 ] || { say "no results clone: not pushed"; exit 1; }

dest="$RESULTS/series/$plan"
mkdir -p "$dest"
rsync -a --delete "$OUT/" "$dest/"
if ! "$PY" -I "$REPO/scripts/private_check.py" "$dest"; then
  say "the private check found something in the series: not pushed"; exit 1
fi
# The Mac's names and its user's, read here and never written down
# (mac/names_check.sh, which fails closed).
if ! found="$("$REPO/mac/names_check.sh" "$dest" "$(id -un)" "$(hostname -s)" \
     "$(scutil --get LocalHostName 2>/dev/null)" "$(scutil --get ComputerName 2>/dev/null)")"; then
  say "a file $found: not pushed, left for review"; exit 1
fi
# One author for every commit, never the account's own: git would otherwise
# make one up from the user and the host name.
commit() { TZ=UTC git -C "$RESULTS" -c user.name="m4pro-runner" \
  -c user.email="m4pro-runner@users.noreply.invalid" commit -q "$@"; }
git -C "$RESULTS" add "series/$plan" || { say "git add failed: not pushed"; exit 1; }
if git -C "$RESULTS" diff --cached --quiet; then
  say "nothing new to commit"
elif ! commit -m "$plan: runner exit $rc"; then
  say "the commit failed: not pushed"; exit 1
fi
if git -C "$RESULTS" push -q; then say "pushed $(git -C "$RESULTS" rev-parse --short HEAD)"; else say "push failed"; exit 1; fi
exit "$rc"
