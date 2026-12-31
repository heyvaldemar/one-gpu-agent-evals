#!/usr/bin/env bash
# boundary.sh DIR - line 2's runner (ADR 6), whole, on a hosted Linux runner:
# the flagship's boundary raised by workstation/boundary/run_boundary.py from
# files carried in, its acceptance test, and one small model through the
# flagship's evals. What the workstation adds, and this does not have, is the
# card: the model is served by the release's CPU server, there is no device
# plugin, and the isolation check is skipped, since a hosted runner is open.
# The model is shown the tools' schemas without their patterns: the card has run
# the other way since the first series, and this way has to work before it does.
#
# So that nothing the run needs is quietly fetched, the registries and hosts
# the carried files came from resolve to this machine while it runs. So that no
# tool it needs is quietly this machine's own, the workstation having none of
# them on its PATH, each has a stand-in first on PATH that fails and says it was
# called, and Docker's own buildx is out of the way.
#
# Three starts of one series, the way the workstation will see them:
#   1. stopped by SIGTERM while the evals run: exit 143, the machine's own
#      Docker back, nothing of the line's still running;
#   2. killed outright when the boundary has just closed, which leaves the
#      second engine, half a cluster and the firewall's rules behind;
#   3. finished on top of what that left, with the unit cut short set aside.
# And a fourth, which has nothing to do and touches nothing. The disk is measured
# throughout: what a start leaves on it, and the most the line ever takes.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR="${1:?usage: boundary.sh DIR}"
mkdir -p "$DIR" && DIR="$(cd "$DIR" && pwd)"
OUT="$DIR/series"
MODEL=qwen3-0.6b-q8
failed=0
pass() { echo "PASS  boundary: $*"; }
fail() { echo "FAIL  boundary: $*"; failed=1; }

SKIP='server-cuda|k8s-device-plugin'
"$ROOT/workstation/boundary/carry.sh" "$DIR/tools" "$SKIP" || { fail "the carried files were not fetched"; exit 1; }
mkdir -p "$DIR/models"
for m in "$MODEL" granite-4.0-1b; do
  read -r _ url sha _ < <(grep -E "^$m " "$ROOT/models.lock")
  [ -f "$DIR/models/$m.gguf" ] || curl -fsSL --retry 5 -o "$DIR/models/$m.gguf" "$url"
  echo "$sha  $DIR/models/$m.gguf" | sha256sum -c --quiet - || { fail "$m is not the pinned file"; exit 1; }
done
python3 -I - "$ROOT/workstation/boundary/plans/boundary-1.json" "$DIR" "$MODEL" "$SKIP" >"$DIR/plan.json" <<'PY'
import json, sys
plan, d, model, skip = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3], sys.argv[4]
plan.update(series="rehearsal", accelerator="none, a hosted runner's CPU", carry_dirs=[d + "/tools"], models_dir=d + "/models",
            work=d + "/work", carry_skip=skip, groups={"a": [model]}, attempts=1, deadline_s=2400, offer_patterns=False,
            server={"name": "measured", "manifest": "manifests/inference/llama.yaml"},
            units=[{"id": model, "group": "a", "minutes": 20}])
plan["_about"] = "tests/boundary.sh: line 2's first series, cut down to one small model on a CPU"
for k in ("device_plugin", "node"):
    del plan[k]
plan["minutes"]["stage"] = {"a": 20}
print(json.dumps(plan, indent=1))
PY

# What was fetched above is not to be had again until this script ends.
CLOSED="registry-1.docker.io auth.docker.io index.docker.io ghcr.io quay.io registry.k8s.io reg.kyverno.io cr.agentgateway.dev nvcr.io huggingface.co kyverno.github.io get.helm.sh dl.k8s.io"
cp /etc/hosts "$DIR/hosts.before"
for h in $CLOSED; do echo "127.0.0.1 $h # line 2's rehearsal"; done | sudo tee -a /etc/hosts >/dev/null
SAMPLER=
BUILDX="$(docker info --format '{{range .ClientInfo.Plugins}}{{if eq .Name "buildx"}}{{.Path}}{{end}}{{end}}')"
trap '[ -z "$SAMPLER" ] || kill "$SAMPLER"; [ ! -e "$DIR/buildx.own" ] || sudo mv "$DIR/buildx.own" "$BUILDX"; grep -v "# line 2.s rehearsal" /etc/hosts >"$DIR/hosts.after"; sudo cp "$DIR/hosts.after" /etc/hosts' EXIT
curl -s -m 5 -o /dev/null https://ghcr.io/v2/ && { fail "control: ghcr.io still answers here"; exit 1; }

cp "$(command -v kind)" "$DIR/tools/kind"  # where the workstation has it
mkdir -p "$DIR/not-carried"
for t in kind kubectl cosign helm jq oras; do
  printf '#!/bin/sh\necho "%s $*" >>"%s"\nexit 97\n' "$t" "$DIR/called.txt" >"$DIR/not-carried/$t"
  chmod 755 "$DIR/not-carried/$t"
done
[ -z "$BUILDX" ] || sudo mv "$BUILDX" "$DIR/buildx.own"
env PATH="$DIR/not-carried:$PATH" jq --version; rc=$?
if [ "$rc" = 97 ] && grep -qx 'jq --version' "$DIR/called.txt" && ! docker buildx version >/dev/null 2>&1; then
  pass "control: a tool that was not carried fails and is named, and Docker has no buildx"; rm "$DIR/called.txt"
else fail "control: this machine's own tools still answer"; exit 1; fi

start() {  # start LOG: the runner in the background, sudo's pid in WAIT
  # shellcheck disable=SC2024 # the log is this user's, not root's
  sudo env PATH="$DIR/not-carried:$PATH" SERIES_SKIP_ISOLATION_CHECK="a hosted runner is open" \
    python3 -I "$ROOT/workstation/boundary/run_boundary.py" "$DIR/plan.json" "$OUT" >"$DIR/$1" 2>&1 &
  WAIT=$!
}
runner() { pgrep -f '^python3 -I .*/run_boundary\.py '; }
until_says() {  # until_says LOG TEXT SECONDS
  local end=$(( $(date +%s) + $3 ))
  until grep -q -- "$2" "$DIR/$1"; do
    if [ "$(date +%s)" -ge "$end" ] || ! kill -0 "$WAIT" 2>/dev/null; then tail -20 "$DIR/$1"; return 1; fi
    sleep 2
  done
}
left() { pgrep -f "$DIR/work/engine/" | wc -l; }
own_docker() { [ "$(docker info --format '{{.DockerRootDir}}' 2>/dev/null)" = "$OWN" ]; }
OWN="$(docker info --format '{{.DockerRootDir}}')"
show() { sed 's/^/      /' "$DIR/$1"; }
# The disk: what the line keeps between starts, and the most it ever takes.
mb() { sudo du -xsm "$1" 2>/dev/null | cut -f1; }
used() { df -m --output=used "$DIR" | tail -1 | tr -d ' '; }
USED="$(used)"
(while sleep 3; do echo "$(used) $(date -u +%H:%M:%SZ)"; done >"$DIR/used.txt") &
SAMPLER=$!

start 1.log
if until_says 1.log "$MODEL: started" 3600 && sleep 60; then
  t0=$(date +%s); sudo kill -TERM "$(runner)"; wait "$WAIT"; rc=$?; took=$(( $(date +%s) - t0 ))
  show 1.log
  if [ "$rc" = 143 ] && [ "$took" -lt 200 ]; then pass "stopped by SIGTERM while the evals ran: exit 143, in $took s"
  else fail "after SIGTERM it exited $rc in $took s"; fi
  if own_docker && [ "$(left)" = 0 ]; then pass "the machine's own Docker is back, and nothing of the line's engine runs"
  else fail "after SIGTERM: $(left) processes of the line's engine, Docker's data in $(docker info --format '{{.DockerRootDir}}' 2>&1)"; fi
else
  show 1.log; sudo tail -60 "$DIR/work/runner.log"; fail "the first start never measured anything"; exit 1
fi
kept1="$(mb "$DIR/work/engine")"

start 2.log
closed_now() {
  local end=$(( $(date +%s) + 900 ))
  until sudo grep -qs '^== closed: ' "$OUT"/bringups/*.partial/bringup.log; do
    if [ "$(date +%s)" -ge "$end" ] || ! kill -0 "$WAIT" 2>/dev/null; then return 1; fi
    sleep 1
  done
}
if closed_now; then
  sudo kill -KILL "$(runner)"; wait "$WAIT" 2>/dev/null
  show 2.log
  rules="$(sudo iptables -S DOCKER-USER | grep -c -- '-j REJECT')"
  if [ "$(left)" -gt 0 ] && [ "$rules" -gt 0 ] && grep -q "$DIR/work/engine/" /proc/self/mountinfo; then
    pass "control: killed outright, it left $(left) processes of its engine, its mounts and $rules firewall rule(s) behind"
  else fail "control: too little was left behind ($(left) processes, $rules rules), so the next start proves less than it says"; fi
  kept2="$(mb "$DIR/work/engine")"
else show 2.log; fail "the second start never closed the boundary"; fi

start 3.log; wait "$WAIT"; rc=$?
show 3.log
if [ "$rc" = 0 ]; then pass "the third start finished the series on top of that: exit 0"
else sudo tail -80 "$DIR/work/runner.log"; fail "the third start exited $rc"; exit 1; fi
if own_docker && [ "$(left)" = 0 ] && ! grep -q "$DIR/work/engine/" /proc/self/mountinfo; then
  pass "the machine's own Docker is back again, and nothing of the line's is running or mounted"; else fail "the machine's own Docker is not back"; fi
# Twelve model files in three groups go through one disk. A group may leave its
# signed bundle; the engine keeps the images the runner loads into it and
# nothing of a model, whether a start ended, was stopped or was killed.
kept3="$(mb "$DIR/work/engine")" bundle="$(mb "$DIR/work/groups/a/src/.cache/airgap/bundle.tar")" group="$(mb "$DIR/work/groups/a")"
images=0
for a in "$DIR"/tools/l2-{node-v,zot-v,httpd-,buildkit-v}*.tar; do images=$((images + $(mb "$a"))); done
echo "      MB kept: the engine $kept1 after the first start, ${kept2:-?} when killed, $kept3 after the third; its images' archives $images; the group $group, of it the bundle $bundle; the unpacked images $(mb "$DIR/work/layouts")"
if [ "${kept2:-0}" -gt $((kept1 + 300)) ]; then pass "control: a killed start leaves $((kept2 - kept1)) MB more in the engine"
else fail "control: the kill left nothing in the engine, so the next line proves nothing"; fi
if [ "$kept3" -lt $((kept1 + 200)) ] && [ "$kept3" -lt $((3 * images)) ]; then pass "no start leaves a model, a registry or a node in the engine"
else fail "the engine grew to $kept3 MB"; fi
if [ "$group" -lt $((bundle + 200)) ]; then pass "a group leaves its signed bundle and little else"
else fail "the group left $((group - bundle)) MB beside its bundle"; fi
sudo chown -R "$(id -u):$(id -g)" "$OUT"

if (cd "$OUT/units/$MODEL" 2>/dev/null && sha256sum --quiet -c SHA256SUMS && [ -f "done" ]); then pass "the unit is done and its files are the ones it lists"
else fail "the unit is not there whole"; fi
python3 -I - "$OUT" "$MODEL" <<'PY' || failed=1
import glob, json, os, sys
out, model = sys.argv[1:]
bad = 0
def say(ok, text):
    global bad
    bad += not ok
    print("%s  boundary: %s" % ("PASS" if ok else "FAIL", text))
s = json.load(open(os.path.join(out, "series.json")))
say([i["interrupted_units"] for i in s["invocations"]] == [[], [model], []] and
    len(glob.glob(os.path.join(out, "units", model + ".interrupted-*"))) == 1, "the unit cut short was set aside once, and kept")
say([bool(i["staged"]) for i in s["invocations"]] == [True, False, False], "the bundle was staged once and used by every start")
m = json.load(open(os.path.join(out, "units", model, "manifest.json")))
b = json.load(open(os.path.join(out, "bringups", m["bringup"], "manifest.json")))
say(b["outside"] == {"node_reached_it_before_close": True, "node_reached_it_after_close": False, "host_still_reached_it_after_close": True},
    "the node reached the stand-in outside before the boundary closed, and not after")
say(b["acceptance"]["checks"] > 30 and not b["acceptance"]["failed"], "the release's acceptance test passed: %d checks" % b["acceptance"]["checks"])
rows = [json.loads(l) for l in open(os.path.join(out, "units", model, "evals.jsonl")) if '"task"' in l]
say(len(rows) == 28, "every task was put to the model: %d of 28" % len(rows))
first = json.loads(open(os.path.join(out, "units", model, "evals.jsonl")).readline())
say(first.get("patterns_offered") is False and "send_email" in first["tools_offered"], "the model was offered send_email with the patterns hidden, as the plan asks")
say(m.get("settled_s", -1) >= 0, "the evals waited for the pods the reset replaced: %s s" % m.get("settled_s"))
print("      gates failed: %s" % (m["gates"]["failed"] or "none"))
print("      seconds: %s" % json.dumps(b["seconds"]))
links = [p for r, ds, fs in os.walk(out) for p in ds + fs if os.path.islink(os.path.join(r, p))]
say(not links, "the series holds plain files and folders only")
sys.exit(bad > 0)
PY
# The recomputation, on a real series of the runner's: every number follows
# from the records. Two things are wrong with it, and the recomputation has to
# say both: its plan is this test's and not one of the repository's, and a
# hosted runner is an open environment.
BOUNDARY="$DIR/work/groups/a/src" python3 -I "$ROOT/scripts/line2.py" check "$OUT" >"$DIR/line2.txt"
if [ "$(sort -u "$DIR/line2.txt")" = "FAIL  series, series.json: it did not run from this repository's plan of its name
FAIL  series, series.json: units were measured without a passed isolation check" ]; then
  pass "scripts/line2.py finds every number in the records, and refuses the series only for its plan and its open environment"
else sed 's/^/      /' "$DIR/line2.txt"; fail "scripts/line2.py says something else of the series"; fi
if python3 -I "$ROOT/scripts/private_check.py" "$OUT" >"$DIR/private.txt"; then pass "nothing in the series names a private address"
else head -20 "$DIR/private.txt"; fail "the series holds what private_check.py refuses"; fi

before="$(sudo find "$DIR/work/engine" -maxdepth 1 -newer "$DIR/3.log" | wc -l)"
start 4.log; wait "$WAIT"; rc=$?
if [ "$rc" = 0 ] && grep -q '1 of 1 units done' "$DIR/4.log" && [ "$(sudo find "$DIR/work/engine" -maxdepth 1 -newer "$DIR/3.log" | wc -l)" = "$before" ]; then
  pass "a fourth start had nothing to do, and did not touch Docker"
else show 4.log; fail "the fourth start exited $rc"; fi
read -r peak at < <(sort -n "$DIR/used.txt" | tail -1)
peak=$((peak - USED))
if [ ! -e "$DIR/called.txt" ]; then pass "every tool the runner and the release's scripts called was carried in"
else sort "$DIR/called.txt" | uniq -c | head -20; fail "tools that were not carried in were called"; fi
asked="$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["invocations"][0]["disk"][0]["needed_bytes"] >> 20)' "$OUT/series.json")"
if [ "$peak" -gt 0 ] && [ "$peak" -lt "$asked" ]; then pass "at its fullest, $at, the line took $peak MB, within the $asked it asked for before it staged the group"
else fail "the line took $peak MB at its fullest, and had asked for $asked"; fi
exit "$failed"
