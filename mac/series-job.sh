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
# The machine stays awake and on its clocks for the whole series.
caffeinate -i -s "$PY" -I "$REPO/mac/run_series.py" "$REPO/mac/plans/$plan.json" "$OUT"
rc=$?
say "runner exit $rc"

dest="$RESULTS/series/$plan"
mkdir -p "$dest"
rsync -a --delete "$OUT/" "$dest/"
if ! "$PY" -I "$REPO/scripts/private_check.py" "$dest"; then
  say "the private check found something in the series: not pushed"; exit 1
fi
# The Mac's names as whole words (a host name, a computer name), and the
# user's name only where it locates something: in a home path or before an @.
# A short user name is a common word ("ops" is in llama.cpp's own logs), so
# it is never matched bare.
user="$(id -un)"
hits=""
while IFS= read -r n; do
  [ -n "$n" ] || continue
  hits="$hits$(grep -rlwF -- "$n" "$dest" | head -n 1)"
done < <(printf '%s\n' "$(hostname -s)" "$(scutil --get LocalHostName 2>/dev/null)" "$(scutil --get ComputerName 2>/dev/null)" | awk 'length($0) >= 3' | sort -u)
hits="$hits$(grep -rlF -e "/Users/$user/" -e "/Users/$user\"" -e "$user@" -- "$dest" | head -n 1)"
[ -z "$hits" ] || { say "a file names this Mac or its user (${hits#"$dest"/}): not pushed"; exit 1; }
# One author for every commit, never the account's own: git would otherwise
# make one up from the user and the host name.
commit() { TZ=UTC git -C "$RESULTS" -c user.name="Vladimir Mikhalev" \
  -c user.email="10498744+heyvaldemar@users.noreply.github.com" commit -q "$@"; }
git -C "$RESULTS" add "series/$plan"
if git -C "$RESULTS" diff --cached --quiet; then
  say "nothing new to commit"
elif ! commit -m "$plan: runner exit $rc"; then
  say "the commit failed: not pushed"; exit 1
fi
if git -C "$RESULTS" push -q; then say "pushed $(git -C "$RESULTS" rev-parse --short HEAD)"; else say "push failed"; exit 1; fi
exit "$rc"
