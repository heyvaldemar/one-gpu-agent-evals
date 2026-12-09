#!/usr/bin/env bash
# names_check.sh DIR USER NAME... - exit 1, with the first file that names this
# machine or its user, when any file under DIR does; exit 0 when none does.
# mac/series-job.sh runs it on a series before the push, with the Mac's host
# and computer names and the user running it, read at run time and never
# written down. It fails closed:
#   - each NAME of six characters or more anywhere, in any case, as part of
#     another word too;
#   - each NAME of three to five characters as a whole word in any case: a
#     host name the network hands out can be three letters, and inside other
#     words it stops series for the hardware's own model name;
#   - except a NAME that is a generic word the runner writes itself (mac,
#     imac, macbook, localhost, in any case): a network can hand out such a
#     name, and it names no machine;
#   - USER as a whole word in any case, which also covers a home path, an
#     address before an @ and a ~USER.
# A short user name is a common word, so a series may be stopped for a word
# that names nothing; the job then leaves it unpushed for review, which is
# the safe side. The output names the file, never the text.
set -uo pipefail
dir="${1:?usage: names_check.sh DIR USER NAME...}"
user="${2:?usage: names_check.sh DIR USER NAME...}"
shift 2
first() { grep -rliF "$@" -- "$dir" 2>/dev/null | head -n 1; }
for n in "$@"; do
  [ "${#n}" -ge 3 ] || continue
  case "$(printf '%s' "$n" | tr '[:upper:]' '[:lower:]')" in mac|imac|macbook|localhost) continue ;; esac
  if [ "${#n}" -ge 6 ]; then hit="$(first -e "$n")"; else hit="$(first -w -e "$n")"; fi
  [ -z "$hit" ] || { echo "names this machine: ${hit#"$dir"/}"; exit 1; }
done
hit="$(grep -rliwF -e "$user" -- "$dir" 2>/dev/null | head -n 1)"
[ -z "$hit" ] || { echo "names this machine's user: ${hit#"$dir"/}"; exit 1; }
exit 0
