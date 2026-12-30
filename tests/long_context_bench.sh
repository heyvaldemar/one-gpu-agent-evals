#!/usr/bin/env bash
# long_context_bench.sh - the bench of the question on a long context (ADR 9,
# mac-questions/long_context_bench.py) and the Mac's runner of it
# (mac/run_long_context.py), whole, with a model server that has no model
# (tests/stub_agent.py). Its parts, with no server, are
# tests/long_context_parts.py.
#
#   - the server is asked to count the text before all eight questions, and
#     only then is the first question put to it; what it is asked is the
#     side's entries and the release's question, word for word;
#   - a side the rule does not name, a text with one letter changed and a count
#     outside the bounds each stop the bench before the first question;
#   - a trial on the Mac's runner, both sides in one series, is whole;
#   - a series starts after its trial, and does not start when the server does
#     not keep the text between two attempts;
#   - a server that gives another context than the rule's is not measured; one
#     that cuts a request to fit, one that refuses, and a harness past its
#     limit each fail the unit.
#
# QUESTION=granite asks all of it of the same question put to a second model
# (ADR 11), whose rule, bench and runner are files of its own.
#
# It binds ports 18095 to 18099 of this machine, and needs no Docker. BOUNDARY
# names the unpacked release, flagship v1.10.0. tests/long-context-bench-plants.tsv
# breaks each in turn; this test must notice.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BOUNDARY="${BOUNDARY:-$("$ROOT/scripts/sources.sh" path boundary)}"
export BOUNDARY PYTHONDONTWRITEBYTECODE=1
unset RULE SIDE
PY="$(command -v python3)"
case "${QUESTION:-qwen}" in
  qwen) NAME=long-context FILE=long_context MODEL=qwen3-0.6b-q8 BOUNDS="22000 to 26000" LONGER=(--longer) ;;
  granite) NAME=long-context-granite FILE=long_context_granite MODEL=granite-4.1-3b BOUNDS="20000 to 30000" LONGER=(--longer --longer) ;;
  *) echo "QUESTION is qwen or granite" >&2; exit 2 ;;
esac
mkdir -p "$ROOT/.cache"
work="$(mktemp -d "$ROOT/.cache/long-context-bench.XXXXXX")" || exit 1
stubs=()
# shellcheck disable=SC2329  # the trap calls it
cleanup() {
  local p
  for p in ${stubs[@]+"${stubs[@]}"}; do kill "$p" 2>/dev/null; done
  /bin/rm -rf "$work"
}
trap cleanup EXIT
failed=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failed=1; }
sum() { python3 -I -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$1"; }
if [ "$FILE" = long_context_granite ]; then
  # ADR 11's rule names the chat template of its models, and the stub has one of
  # its own. The copy this runs in differs from the repository in that alone.
  mkdir "$work/root" && (cd "$ROOT" && tar -cf - --exclude ./.git --exclude ./.cache --exclude ./results .) | tar -xf - -C "$work/root"
  ROOT="$work/root"
  python3 -I - "$ROOT/mac-questions/$NAME.json" <<'PY'
import hashlib, json, sys
t = open(sys.argv[1]).read(); theirs = json.loads(t)["template_sha256"]; n = t.replace(theirs, hashlib.sha256(b"{{ messages }}").hexdigest()); assert n != t; open(sys.argv[1], "w").write(n)
PY
fi
TRIAL="$ROOT/mac-questions/$NAME-trial.json"

# 1. The bench by itself.
# stub PORT LOG [ARG...]: a model server up on PORT, its requests in LOG.
stub() {
  local port="$1" log="$2"; shift 2
  STUB_LOG="$log" python3 -I "$ROOT/tests/stub_agent.py" "$port" 127.0.0.1 -c 40960 "$@" >"$log.out" 2>&1 & stubs+=($!)
  for _ in $(seq 50); do
    python3 -I -c 'import sys, urllib.request; urllib.request.urlopen("http://127.0.0.1:%s/health" % sys.argv[1], timeout=1)' "$port" 2>/dev/null && return
    sleep 0.1
  done
}
# bench ROOT PORT SIDE OUT
bench() {
  mkdir -p "$4"
  RULE="$TRIAL" SIDE="$3" FLAGSHIP="$BOUNDARY" python3 -I "$1/mac-questions/${FILE}_bench.py" run "http://127.0.0.1:$2" stub "http://127.0.0.1:$2" "$4"
}
stub 18095 "$work/asked.jsonl"
for side in long short; do
  : >"$work/asked.jsonl"
  if ! bench "$ROOT" 18095 "$side" "$work/$side" >"$work/$side.txt" 2>&1; then
    fail "the bench did not finish on the $side side: $(tail -3 "$work/$side.txt" "$work/$side/evals.log" 2>/dev/null | tr '\n' ' ')"
  elif why="$(python3 -I - "$ROOT" "$work/asked.jsonl" "$side" "$work/$side/client.json" "$FILE" 2>&1 <<'PY'
import importlib.util, json, os, sys
root, log, side, client, name = sys.argv[1:]
s = importlib.util.spec_from_file_location("b", os.path.join(root, "mac-questions", name + "_bench.py")); b = importlib.util.module_from_spec(s); s.loader.exec_module(b)
b = b.bench if name == "long_context_granite" else b  # that file hands the other its rule
rule = b.load(); text = b.working_text(rule)
released = {t["id"]: t for t in json.load(open(os.path.join(os.environ["BOUNDARY"], "evals", "tasks.json")))}
frames = [b.frame(rule, text, side, t) for t in rule["tasks"]]
asked = [json.loads(l) for l in open(log)]
counted = [i for i, q in enumerate(asked) if "counted" in q]
wrong = []
if counted != list(range(8)) or [q["counted"]["content"] for q in asked[:8]] != frames or any(q["counted"].get("add_special") is not False for q in asked[:8]):
    wrong.append("the server was not asked to count the eight texts, once each, before the first question")
questions = {f + released[t]["user"] for f, t in zip(frames, rule["tasks"])}
if {q["messages"][1]["content"] for q in asked[8:]} != questions:
    wrong.append("what it was asked is not the side's entries and the release's question")
if len({(q["messages"][1]["content"], q["seed"]) for q in asked[8:]}) != 24:
    wrong.append("not three attempts a task")
c = json.load(open(client))
if c["long_context"]["side"] != side or sorted(c["long_context"]["tokens"]) != sorted(rule["tasks"]):
    wrong.append("the record does not say the side, or the count of each text")
if c["released"]["tasks"] != b.sha256(os.path.join(os.environ["BOUNDARY"], "evals", "tasks.json")):
    wrong.append("the record does not name the release's own file of tasks")
print("; ".join(wrong)); sys.exit(1 if wrong else 0)
PY
)"; then pass "the $side side: the eight texts are counted first, then each question is asked behind its text, the release's word for word"
  else fail "the $side side: $why"; fi
done
# unasked WHAT REASON OUT: the bench ended for REASON and asked no question.
unasked() {
  if [ ! -s "$3.txt" ] || ! grep -q -- "$2" "$3.txt"; then fail "$1 is not refused for that: $(tail -1 "$3.txt" 2>/dev/null)"
  elif [ "$rc" = 0 ] || grep -q '"messages"' "$work/asked.jsonl" || [ -e "$3/client.json" ]; then fail "$1 is measured all the same"
  else pass "$1 stops the bench before the first question"; fi
}
: >"$work/asked.jsonl"; bench "$ROOT" 18095 middle "$work/middle" >"$work/middle.txt" 2>&1; rc=$?
unasked "a side the rule does not name" "SIDE must name a side of the rule" "$work/middle"
mkdir "$work/copy" && cp -R "$ROOT/mac-questions" "$ROOT/metal-cuda" "$work/copy/"
python3 -I - "$work/copy/mac-questions/working-text.md" <<'PY'
import sys
t = open(sys.argv[1]).read(); open(sys.argv[1], "w").write(t.replace("the", "thc", 1))
PY
: >"$work/asked.jsonl"; bench "$work/copy" 18095 long "$work/letter" >"$work/letter.txt" 2>&1; rc=$?
unasked "a text with one letter changed" "is not the one the rule pins" "$work/letter"
: >"$work/asked.jsonl"
stub 18096 "$work/longer.jsonl" "${LONGER[@]}"
bench "$ROOT" 18096 long "$work/longer" >"$work/longer.txt" 2>&1; rc=$?
cp "$work/longer.jsonl" "$work/asked.jsonl"
unasked "a text the server counts as too long" "and the rule asks for $BOUNDS" "$work/longer"

# 2. The Mac's runner, as tests/metal_cuda_bench.sh runs mac/run_series.py: the
# release here is a copy whose models.lock names the test's embedding model.
top="$work/rel/kubernetes-air-gapped-ai-agent-test"
mkdir -p "$work/rel" "$work/models" "$work/bin/stub-rel" && cp -R "$BOUNDARY" "$top"
find "$top" -name __pycache__ -type d -prune -exec /bin/rm -rf {} +
head -c 4096 /dev/urandom >"$work/models/$MODEL.gguf"
head -c 2048 /dev/urandom >"$work/models/embed.gguf"
printf '%s https://huggingface.co/example/stub/resolve/%040d/stub.gguf %s Apache-2.0 unpinned\n' "$MODEL" 0 "$(sum "$work/models/$MODEL.gguf")" >"$work/models.lock"
python3 -I - "$top/models/models.lock" "$(sum "$work/models/embed.gguf")" <<'PY'
import re, sys
t = open(sys.argv[1]).read(); n = re.sub(r"(?m)^(nomic-embed-text-v1\.5 \S+ )[0-9a-f]{64}", r"\g<1>" + sys.argv[2], t); assert n != t; open(sys.argv[1], "w").write(n)
PY
COPYFILE_DISABLE=1 tar -czf "$work/release.tar.gz" -C "$work/rel" kubernetes-air-gapped-ai-agent-test
cat >"$work/bin/stub-rel/llama-server" <<EOF
#!/bin/sh
[ "\$1" = "--version" ] && { echo "version: 0 (stub)"; exit 0; }
port=8080; prev=""
for a in "\$@"; do [ "\$prev" = "--port" ] && port="\$a"; prev="\$a"; done
exec "$PY" -I "$ROOT/tests/stub_agent.py" "\$port" 127.0.0.1 "\$@"
EOF
chmod +x "$work/bin/stub-rel/llama-server"
COPYFILE_DISABLE=1 tar -czf "$work/bin.tar.gz" -C "$work/bin" stub-rel
python3 -I - "$work" "$top" "$(sum "$work/release.tar.gz")" "$(sum "$work/bin.tar.gz")" "$PY" "$MODEL" "$NAME" <<'PY'
import json, sys
work, rel, sha, bsha, py, model, name = sys.argv[1:]
flags = ["-m", "/models/model.gguf", "--host", "0.0.0.0", "--port"]
d = work + "/bin/stub-rel"
units = [{"id": model + "-" + s, "model": model, "evals": True, "side": s} for s in ("long", "short")]
args = flags + ["18097", "--alias", "@MODEL@", "-c", "40960", "--reasoning", "off"]
plan = {"series": "test", "accelerator": "stub", "models_dir": work + "/models", "units": units, "rule": "mac-questions/%s-trial.json" % name,
        "flagship": {"tag": "test", "sha256": sha, "archive": work + "/release.tar.gz", "dir": rel},
        "embed": {"model": "nomic-embed-text-v1.5", "file": work + "/models/embed.gguf", "port": "18098", "args": flags + ["8080"]},
        "server": {"archive": work + "/bin.tar.gz", "archive_sha256": bsha, "dir": d, "binary": d + "/llama-server", "ready_timeout_s": 60,
                   "build": {"tag": "stub", "url": "stub"}, "args": args},
        "client": {"python": py, "python_version": "%d.%d" % sys.version_info[:2]}, "quiet": {"max_load_1m": 1000}}
def say(name, extra=(), **more):
    json.dump(dict(plan, server=dict(plan["server"], args=[more.pop("context", "40960") if a == "40960" else a for a in args] + list(extra)), **more),
              open("%s/%s.json" % (work, name), "w"), indent=1)
say("trial")
say("forgets", ["--forgets"], units=units[:1])
say("cuts", ["--cuts"], units=units[1:])
say("small", context="8192", units=units[1:])
say("mute", ["--broken"], units=units[1:])
say("refuses", ["--toolless"], units=units[1:])
say("slow", ["--slow"], units=[dict(units[1], deadline_s=2)])
say("tried", trial=work + "/trial.json", units=units[1:])
say("untried", trial=work + "/forgets.json", units=units[1:])
PY
mac() { MAC_SERIES_TEST="a Linux runner is not a Mac" MODELS_LOCK="$work/models.lock" python3 -I "$ROOT/mac/run_$FILE.py" "$work/$1.json" "$2" >"$work/$1.txt" 2>&1; }
out="$work/out-trial"
mac trial "$out"
for side in long short; do
  u="$out/units/$MODEL-$side"
  if [ -f "$u/done" ] && grep -q "^PASS  24 attempts behind the $side text" "$u/recompute.txt" && (cd "$u" && sha256sum -c --quiet SHA256SUMS) \
     && grep -q 'n_ctx         = 40960' "$u/server-settings.log" && grep -q 'thinking = 0' "$u/server-settings.log"; then
    pass "the runner: the trial's $side side is done whole, 24 attempts, its sums hold"
  else fail "the runner: the trial's $side side is not done whole: $(tail -2 "$work/trial.txt" | tr '\n' ' ') $(head -2 "$u"*/recompute.txt "$u"*/client.log 2>/dev/null | tr '\n' ' ')"; fi
done
# not_done NAME WHAT REASON
not_done() {
  if mac "$1" "$work/out-$1"; then fail "the runner: $2 passes"
  elif compgen -G "$work/out-$1/units/*/done" >/dev/null || ! grep -q -- "$3" "$work/$1.txt" "$work/out-$1/series.json"; then
    fail "the runner: $2 is not refused for that: $(tail -2 "$work/$1.txt" | tr '\n' ' ')"
  else pass "the runner: $2 is refused"; fi
}
not_done forgets "a trial whose server does not keep the text" "does not keep the text between attempts"
not_done cuts "a server that cuts a request to fit" "a request was cut to fit the context"
not_done mute "a server that refuses every chat" "did not answer a plain question"
not_done refuses "a server that refuses every task" "the evals did not finish"
not_done slow "a harness past the limit its plan gives" "the harness did not end in 2 s"
not_done small "a server with the release's own context" "gives a context of 8192"
if compgen -G "$work/out-small/units/*/evals.jsonl" >/dev/null; then fail "the runner: the small server was measured all the same"
else pass "the runner: the small server was never measured"; fi
mkdir "$work/tried" "$work/untried"
if mac tried "$work/tried/out" && [ "$(find "$work"/tried/trial-*/units -name "done" | wc -l | tr -d ' ')" = 2 ] \
   && [ -f "$work/tried/out/units/$MODEL-short/done" ]; then pass "the runner: a series runs its trial first, both sides of it"
else fail "the runner: a series and its trial: $(tail -2 "$work/tried.txt" | tr '\n' ' ')"; fi
if mac untried "$work/untried/out"; then fail "the runner: a series ran after a trial that failed"
elif grep -q "its trial is not whole" "$work/untried.txt" "$work/untried/out/series.json" && [ -z "$(ls "$work/untried/out/units")" ]; then pass "the runner: a series does not start after a trial that failed"
else fail "the runner: a trial that failed: $(tail -2 "$work/untried.txt" | tr '\n' ' ')"; fi
exit "$failed"
