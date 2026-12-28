#!/usr/bin/env bash
# outside.sh <up|down|reached FROM...> - a world outside the boundary, for an
# environment that has none.
#
# The closed environment of ADR 3 has no route out, so on it the flagship's
# test "a pod cannot reach 1.1.1.1" passes whether or not the flagship's own
# firewall is there: nothing answers either way. This puts something there
# that answers. A network namespace of the environment's own takes the four
# public addresses that test tries (tests/e2e/run.sh in the release), behind
# a pair of virtual interfaces with documentation addresses (RFC 5737), and
# outside.py listens in it on the ports it tries and answers DNS. Nothing
# leaves the machine: the namespace has no other interface.
#
#   up         the namespace, its addresses, the routes to them, the listener
#   reached    run FROM (a command prefix, such as docker exec NODE) with
#              curl http://1.1.1.1/ after it: 0 when the stand-in answered it,
#              1 when it did not
#   down       all of it gone, whatever was there of it
#
# The isolation check denies these same addresses and must pass before `up`.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
NS=line2-outside
NEAR=l2-near FAR=l2-far
ADDRESSES=(1.1.1.1 8.8.8.8 9.9.9.9 140.82.112.3)
down() {
  local pids
  pids="$(sudo ip netns pids "$NS" 2>/dev/null)"
  # shellcheck disable=SC2086 # one word a process
  [ -z "$pids" ] || sudo kill $pids 2>/dev/null
  sudo ip netns del "$NS" 2>/dev/null
  sudo ip link del "$NEAR" 2>/dev/null
  return 0
}
case "${1:-}" in
  up)
    down
    set -e
    sudo ip netns add "$NS"
    sudo ip link add "$NEAR" type veth peer name "$FAR" netns "$NS"
    sudo ip addr add 198.51.100.1/30 dev "$NEAR"
    sudo ip link set "$NEAR" up
    sudo ip -n "$NS" addr add 198.51.100.2/30 dev "$FAR"
    sudo ip -n "$NS" link set "$FAR" up
    sudo ip -n "$NS" link set lo up
    sudo ip -n "$NS" route add default via 198.51.100.1
    for a in "${ADDRESSES[@]}"; do
      sudo ip -n "$NS" addr add "$a/32" dev lo
      sudo ip route replace "$a/32" via 198.51.100.2 dev "$NEAR"
    done
    sudo nohup ip netns exec "$NS" python3 -I "$HERE/outside.py" >/dev/null 2>&1 </dev/null &
    for _ in $(seq 1 20); do
      [ "$(curl -s -m 2 http://1.1.1.1/ 2>/dev/null)" = outside ] && { echo "the stand-in outside answers at ${ADDRESSES[*]}"; exit 0; }
      sleep 0.5
    done
    echo "the stand-in outside never answered" >&2
    exit 1
    ;;
  reached)
    shift
    [ "$("$@" curl -s -m 5 http://1.1.1.1/ 2>/dev/null)" = outside ]
    ;;
  down) down ;;
  *) echo "usage: outside.sh <up|down|reached FROM...>" >&2; exit 2 ;;
esac
