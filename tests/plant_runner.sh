#!/usr/bin/env bash
# plant_runner.sh - tests/plant-violations.py itself, on a made-up repository of
# three words:
#
#   - a plant is caught, missed or stale, one at a time and side by side alike,
#     in the table's order, and a missed or a stale one fails the run;
#   - side by side they do run at the same time;
#   - a test that cannot run beside itself is refused before any plant, which
#     would look caught; by itself, which is the default, it runs.
#
# tests/plant-runner-plants.tsv breaks each in turn; this test must notice.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d "${TMPDIR:-/tmp}/plant-runner.XXXXXX")" || exit 1
trap '/bin/rm -rf "$work"' EXIT
failed=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failed=1; }
export SHARED="$work/shared"
mkdir -p "$work/repo/tests" "$SHARED"
cp "$ROOT/tests/plant-violations.py" "$work/repo/tests/"
printf 'one\ntwo\nthree\n' >"$work/repo/words.txt"
# The test of the made-up repository: it asks for two of the three words.
cat >"$work/repo/words.sh" <<'EOF'
echo start >>"$SHARED/log"; sleep 0.5; echo end >>"$SHARED/log"
grep -q one words.txt && grep -q two words.txt
EOF
# The same, while it holds what only one can hold: a file bash itself creates
# only if it is not there. It holds it for a second, or, told to WAIT, until
# another copy has been refused or so many tenths of a second have passed: on a
# busy machine three copies do not have to start within the same second.
cat >"$work/repo/alone.sh" <<'EOF'
(set -C; : >"$SHARED/held") 2>/dev/null || { : >"$SHARED/refused"; exit 1; }
for _ in $(seq "${WAIT:-10}"); do [ -e "$SHARED/refused" ] && break; sleep 0.1; done
/bin/rm -f "$SHARED/held"
grep -q one words.txt && grep -q two words.txt
EOF
cat >"$work/caught.tsv" <<'EOF'
# file	old	new	what
"words.txt"	"one"	"1"	"the first word"
"words.txt"	"two"	"2"	"the second word"
"words.txt"	"one\ntwo"	""	"both words"
EOF
cp "$work/caught.tsv" "$work/all.tsv"
cat >>"$work/all.tsv" <<'EOF'
"words.txt"	"three"	"3"	"a word nobody asks for"
"words.txt"	"four"	"4"	"a word that is not there"
EOF
# plants TABLE TEST [PLANT_JOBS]: without the third, what the runner does by default.
plants() { (unset PLANT_JOBS; [ -z "${3:-}" ] || export PLANT_JOBS="$3"; PLANTS="$work/$1" python3 -I -u "$work/repo/tests/plant-violations.py" -- bash "$2" 2>&1); }

want="  caught  the first word
  caught  the second word
  caught  both words
  MISSED  a word nobody asks for
  STALE   a word that is not there: the text this plant breaks is no longer in words.txt
5 plants: 3 caught, 1 missed, 1 stale"
for jobs in "" 3; do
  if said="$(plants all.tsv words.sh "$jobs")"; then fail "a missed and a stale plant pass, PLANT_JOBS=${jobs:-unset}"
  elif [ "$(tail -n +2 <<<"$said")" = "$want" ]; then pass "a plant is caught, missed or stale, in the table's order, PLANT_JOBS=${jobs:-unset}"
  else fail "PLANT_JOBS=${jobs:-unset}: $said"; fi
done
: >"$SHARED/log"
if plants caught.tsv words.sh 3 >"$work/said.txt"; then pass "a table whose plants are all caught passes side by side"
else fail "a table whose plants are all caught: $(cat "$work/said.txt")"; fi
# The first three to start and to end are the untouched copies.
most="$(tail -n +7 "$SHARED/log" | awk '$1 == "start" { n++; if (n > m) m = n } $1 == "end" { n-- } END { print m + 0 }')"
if [ "$most" -gt 1 ]; then pass "side by side, $most plants ran at the same time"
else fail "with PLANT_JOBS=3 the plants ran one at a time"; fi
if plants caught.tsv alone.sh >"$work/said.txt"; then pass "a test that cannot run beside itself runs by itself, which is the default"
else fail "a test that cannot run beside itself, by default: $(cat "$work/said.txt")"; fi
/bin/rm -f "$SHARED/held" "$SHARED/refused"
if WAIT=100 plants caught.tsv alone.sh 3 >"$work/said.txt"; then fail "a test that cannot run beside itself passes side by side"
elif grep -q "does not pass its own tests, 3 copies side by side" "$work/said.txt" && ! grep -q caught "$work/said.txt"; then
  pass "a test that cannot run beside itself is refused side by side, before any plant looks caught"
else fail "a test that cannot run beside itself, side by side: $(cat "$work/said.txt")"; fi
exit "$failed"
