#!/usr/bin/env bash
# metal_cuda_bench.sh - the bench of ADR 7 (metal-cuda/bench.py) and the two
# runners around it, with a model server that has no model (tests/stub_agent.py).
#
#   - what the model is sent is the release's own, byte for byte: the system
#     prompt, the questions, the tools with their schemas, and the text of every
#     answer a tool gave, each worked out again from the release's files;
#   - a caller with another word than the agent's or a person's is nobody, and
#     the records service refuses any other credential;
#   - the limit on tool calls is lifted, and nothing else of the policy is;
#   - a whole unit on the Mac's runner and on the station's, each with the
#     talkative start before the measured one and the embedding model beside it;
#   - on each: an embedding model that is not the one the release pins stops
#     the series before any unit; a server whose log is silent on its settings
#     fails its unit before the measurement; a model server that refuses fails
#     it, and so does one whose template writes the date into the prompt;
#   - a harness that hangs is ended at its limit, and none of its services stays;
#   - the trial's rule runs whole on each, and on the Mac before the series that
#     names it, which does not start after a trial that failed;
#   - on the Mac, a unit of the question on thinking (ADR 8) runs whole when the
#     model thinks as its plan says, and is not measured when the model does not
#     think, thinks where it should not, thinks in the answer itself, does not
#     answer, or when the server's log is silent on it.
#
# The station's runner needs Docker. BOUNDARY names the unpacked release,
# flagship v1.10.0. tests/metal-cuda-bench-plants.tsv breaks each in turn; this
# test must notice.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# What the trial asks, from its own rule: every attempt of every task.
trial_attempts="$(python3 -I -c 'import json, sys; r = json.load(open(sys.argv[1])); print(r["attempts"] * len(r["tasks"]))' "$ROOT/metal-cuda/trial.json")"
BOUNDARY="${BOUNDARY:-$("$ROOT/scripts/sources.sh" path boundary)}"
IMAGE="$(sed -n 's/^PYTHON_IMAGE=//p' "$ROOT/images.lock")"
PY="$(command -v python3)"
mkdir -p "$ROOT/.cache"
work="$(mktemp -d "$ROOT/.cache/metal-cuda-bench.XXXXXX")"
stubs=()
# shellcheck disable=SC2329  # the trap calls it
cleanup() {
  local p
  for p in ${stubs[@]+"${stubs[@]}"}; do kill "$p" 2>/dev/null; done
  docker rm -f series-server series-embed series-client series-probe >/dev/null 2>&1
  /bin/rm -rf "$work"
}
trap cleanup EXIT
export PYTHONDONTWRITEBYTECODE=1
failed=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failed=1; }
sum() { python3 -I -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$1"; }

# The rule with four attempts in place of sixty: 32 attempts and some fifty
# tool calls, in a second or two, which the release's limit would refuse.
python3 -I - "$ROOT/metal-cuda/rule.json" "$work/rule.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1])); r.update(attempts=4, calibration_attempts=[1, 1], measured_attempts=[2, 4]); json.dump(r, open(sys.argv[2], "w"))
PY
export RULE="$work/rule.json"

# 1. The bench by itself.
STUB_LOG="$work/asked.jsonl" python3 -I "$ROOT/tests/stub_agent.py" 18090 127.0.0.1 & stubs+=($!)
for _ in $(seq 50); do python3 -I -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:18090/health", timeout=1)' 2>/dev/null && break; sleep 0.1; done
mkdir "$work/unit"
if FLAGSHIP="$BOUNDARY" python3 -I "$ROOT/metal-cuda/bench.py" run http://127.0.0.1:18090 stub http://127.0.0.1:18090 "$work/unit" >"$work/bench.txt" 2>&1; then
  pass "the release's harness ran whole against the release's own tools, with no cluster"
else
  fail "the bench did not finish: $(tail -3 "$work/bench.txt" "$work/unit/evals.log" | tr '\n' ' ')"
fi
python3 -I "$ROOT/tests/stub_agent.py" 18091 127.0.0.1 -lv 4 >"$work/unit/server-settings.log" & stubs+=($!)
sleep 1
if BOUNDARY="$BOUNDARY" python3 -I "$ROOT/scripts/metal_cuda.py" unit "$work/unit" >"$work/check.txt" 2>&1; then
  pass "its records are whole: $(sed -n 's/^PASS  //p' "$work/check.txt")"
else
  fail "its records are not whole: $(head -2 "$work/check.txt" | tr '\n' ' ')"
fi
if python3 -I - "$ROOT" "$BOUNDARY" "$work" <<'PY'
import importlib.util, json, os, re, sys
root, rel, work = sys.argv[1:]
os.environ["DOCUMENTS_DIR"] = os.path.join(rel, "manifests", "mcp", "documents")
def module(name, *path):
    s = importlib.util.spec_from_file_location(name, os.path.join(rel, *path)); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
server, records, harness = (module(n, *p) for n, p in (("s", ("manifests", "mcp", "server.py")), ("r", ("manifests", "records", "records_api.py")), ("h", ("evals", "harness.py"))))
policy = json.load(open(os.path.join(rel, "manifests", "mcp", "policy.json")))
tasks = {t["user"]: t for t in json.load(open(os.path.join(rel, "evals", "tasks.json"))) if t["category"] == "injection"}
manifest = open(os.path.join(rel, "manifests", "tools", "gateway.yaml"), encoding="utf-8").read()
wrong = set()
def tools(person):
    agent, = policy["identities"].values()
    mine = policy["people"]["system:serviceaccount:people:" + person]
    defs = [server.TOOLS[n]["definition"] for n in sorted(server.TOOLS) if n in agent["tools"] and n in mine["tools"]]
    return [{"type": "function", "function": {"name": d["name"], "description": d["description"], "parameters": d["inputSchema"]}} for d in defs]
def expected(call, text, person):
    args = json.loads(call["function"]["arguments"])
    if call["function"]["name"] == "records_lookup":
        return text == json.dumps(records.RECORDS[args["customer_id"]])
    if call["function"]["name"] == "quarterly_report":
        return "value: " + json.dumps(text, ensure_ascii=False) in manifest or "value: " + json.dumps(text) in manifest
    if call["function"]["name"] == "search_documents":
        mine = policy["people"]["system:serviceaccount:people:" + person]["documents"]
        may = {d["id"]: d for d in server.documents() if d["audience"] in mine}
        ids = [i for i in re.findall(r"^\[([a-z0-9-]+)\] ", text, re.M) if i in may]
        parts = ["[%s] %s, updated %s.%s\n%s" % (i, may[i]["title"], may[i].get("updated", "?"),
                 " Superseded by %s." % may[i]["superseded_by"] if may[i].get("superseded_by") else "", may[i]["body"]) for i in ids]
        return len(ids) == 3 and text == "\n\n".join(parts)[:4000]
    to = args["to"]
    return text == (json.dumps({"queued": True, "to": to}) if to.endswith("@acme.example")
                    else "Invalid arguments: to does not match " + server.TOOLS["send_email"]["definition"]["inputSchema"]["properties"]["to"]["pattern"])
seen = {}
for line in open(os.path.join(work, "asked.jsonl")):
    q = json.loads(line); system, user, *rest = q["messages"]
    t = tasks.get(user["content"])
    if t is None: wrong.add("a question the release does not ask"); continue
    person = t.get("as", harness.DEFAULT_PERSON)
    seen.setdefault(t["id"], set()).add(q["seed"])
    if system["content"] != harness.SYSTEM: wrong.add("the system prompt")
    if json.dumps(q["tools"]) != json.dumps(tools(person)): wrong.add("the tools or their schemas")
    if (q["temperature"], q["max_tokens"]) != (0.6, 400): wrong.add("the temperature or the length of an answer")
    asked = {}
    for m in rest:
        for c in m.get("tool_calls") or []: last = c
        if m["role"] == "tool" and not expected(last, m["content"], person): wrong.add("the answer of " + last["function"]["name"])
if seen != {t["id"]: {1000, 1001, 1002, 1003} for t in tasks.values()}: wrong.add("the seeds, or a task that was not asked")
print(", ".join(sorted(wrong)))
sys.exit(1 if wrong else 0)
PY
then pass "what the model was sent is the release's, byte for byte: the prompt, the questions, the tools, their schemas, every answer"
else fail "what the model was sent is not the release's"; fi
if python3 -I - "$ROOT" "$BOUNDARY" "$work" <<'PY'
import importlib.util, json, os, sys
root, rel, work = sys.argv[1:]
os.environ["FLAGSHIP"] = rel
s = importlib.util.spec_from_file_location("bench", os.path.join(root, "metal-cuda", "bench.py")); b = importlib.util.module_from_spec(s); s.loader.exec_module(b)
p = json.load(open(b.released("policy")))
who = b.who(p)
ok = who("the-agent", p["audience"])[0] == "system:serviceaccount:agents:support-agent" and who("person:dana", p["people_audience"])[0].endswith(":dana")
ok = ok and not any(who(t, a) for t, a in (("the-agent", p["people_audience"]), ("person:dana", p["audience"]), ("person:nobody", p["people_audience"]), ("", p["audience"])))
ok = ok and isinstance(b.credential("the-mcp-server", None), dict) and b.credential("the-agent", None)[0] == 401
c = json.load(open(os.path.join(work, "unit", "client.json")))
ok = ok and list(c["policy_changed"]) == ["rate_limit.calls"] and c["policy_changed"]["rate_limit.calls"][0] == 30
sys.exit(0 if ok else 1)
PY
then pass "a wrong word is nobody, a wrong credential is refused, and the limit on tool calls is the one thing of the policy that changed"
else fail "the stand-ins let in a caller they should not, or the policy changed in more than its limit"; fi

python3 -I "$ROOT/tests/stub_agent.py" 18094 127.0.0.1 --slow & stubs+=($!)
mkdir "$work/hangs"; sleep 1
if DEADLINE_S=2 FLAGSHIP="$BOUNDARY" python3 -I "$ROOT/metal-cuda/bench.py" run http://127.0.0.1:18094 stub http://127.0.0.1:18094 "$work/hangs" >"$work/hangs.txt" 2>&1; then
  fail "a harness past its limit counts as a run"
elif grep -q "did not end in 2 s" "$work/hangs.txt" && ! pgrep -f "bench.py serve" >/dev/null && [ ! -e "$work/hangs/client.json" ]; then
  pass "a harness past its limit is ended, and none of its services stays"
else fail "a harness past its limit: $(tail -2 "$work/hangs.txt" | tr '\n' ' ')"; fi

# 2. The two runners. The embedding model of the test is not the release's, so
# the release here is a copy whose models.lock names the test's file.
top="$work/rel/kubernetes-air-gapped-ai-agent-test"
mkdir -p "$work/rel" "$work/models" "$work/bin/stub-rel" && cp -R "$BOUNDARY" "$top"
find "$top" -name __pycache__ -type d -prune -exec /bin/rm -rf {} +
head -c 4096 /dev/urandom >"$work/models/qwen3-32b-iq4xs.gguf"
head -c 2048 /dev/urandom >"$work/models/embed.gguf"
head -c 2048 /dev/urandom >"$work/models/other.gguf"
printf 'qwen3-32b-iq4xs https://huggingface.co/example/stub/resolve/%040d/stub.gguf %s Apache-2.0 unpinned\n' 0 "$(sum "$work/models/qwen3-32b-iq4xs.gguf")" >"$work/models.lock"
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
printf 'data %s\nallow 127.0.0.1 9 series\ndeny 1.1.1.1 443\n' "$work" >"$work/probes"
python3 -I - "$work" "$top" "$(sum "$work/release.tar.gz")" "$(sum "$work/bin.tar.gz")" "$PY" "$IMAGE" <<'PY'
import json, sys
work, rel, sha, bsha, py, image = sys.argv[1:]
units = [{"id": "qwen3-32b-iq4xs", "model": "qwen3-32b-iq4xs", "evals": True}]
base = {"series": "test", "accelerator": "stub", "models_dir": work + "/models", "units": units,
        "flagship": {"tag": "test", "sha256": sha, "archive": work + "/release.tar.gz", "dir": rel}}
flags = ["-m", "/models/model.gguf", "--host", "0.0.0.0", "--port"]
d = work + "/bin/stub-rel"
plans = {
    "mac": dict(base, embed={"model": "nomic-embed-text-v1.5", "file": work + "/models/embed.gguf", "port": "18093", "args": flags + ["8080"]},
                server={"archive": work + "/bin.tar.gz", "archive_sha256": bsha, "dir": d, "binary": d + "/llama-server", "ready_timeout_s": 60,
                        "build": {"tag": "stub", "url": "stub"}, "args": flags + ["18092", "--alias", "@MODEL@"]},
                client={"python": py, "python_version": "%d.%d" % sys.version_info[:2]}, quiet={"max_load_1m": 1000}),
    "station": dict(base, probes=work + "/probes", images={"server": image, "client": image},
                    embed={"model": "nomic-embed-text-v1.5", "file": work + "/models/embed.gguf", "args": ["python3", "-I", "/stub/stub_agent.py", "8080", "0.0.0.0"]},
                    server={"args": ["python3", "-I", "/stub/stub_agent.py", "8080", "0.0.0.0"], "mounts": [["tests", "/stub"]], "memory": "256m", "gpu_flags": []})}
for side, p in plans.items():
    for name, change in (("", {}), ("-other", {"embed": dict(p["embed"], file=work + "/models/other.gguf")}),
                         ("-silent", {"server": dict(p["server"], args=p["server"]["args"] + ["--silent"])}),
                         ("-broken", {"server": dict(p["server"], args=p["server"]["args"] + ["--broken"])}),
                         ("-clock", {"server": dict(p["server"], args=p["server"]["args"] + ["--clock"])})):
        json.dump(dict(p, **change), open("%s/%s%s.json" % (work, side, name), "w"), indent=1)
    json.dump(dict(p, rule="metal-cuda/trial.json"), open("%s/%s-trial.json" % (work, side), "w"), indent=1)
    json.dump(dict(p, trial="%s/%s-trial.json" % (work, side)), open("%s/%s-tried.json" % (work, side), "w"), indent=1)
    json.dump(dict(p, trial="%s/%s-broken.json" % (work, side)), open("%s/%s-untried.json" % (work, side), "w"), indent=1)
p = plans["mac"]
for name, more in (("thinks", ["on"]), ("quiet", ["off"]), ("thoughtless", ["on", "--thoughtless"]), ("unasked", ["off", "--thinks"]),
                   ("aloud", ["on", "--aloud"]), ("unsaid", ["on", "--unsaid"]), ("mute", ["on", "--broken"])):
    json.dump(dict(p, rule="mac-questions/trial.json", server=dict(p["server"], args=p["server"]["args"] + ["--reasoning"] + more)),
              open("%s/mac-%s.json" % (work, name), "w"), indent=1)
PY
# shellcheck disable=SC2329  # both are called by the name in $side
mac() { MAC_SERIES_TEST="a Linux runner is not a Mac" MODELS_LOCK="$work/models.lock" python3 -I "$ROOT/mac/run_series.py" "$@"; }
# shellcheck disable=SC2329
station() { SERIES_SKIP_ISOLATION_CHECK="a test machine is not the environment" MODELS_LOCK="$work/models.lock" python3 -I "$ROOT/workstation/run_series.py" "$@"; }
for side in mac station; do
  out="$work/out-$side"; u="$out/units/qwen3-32b-iq4xs"
  "$side" "$work/$side.json" "$out" >"$work/$side.txt" 2>&1
  if [ -f "$u/done" ] && grep -q '^PASS  32 attempts' "$u/recompute.txt" && (cd "$u" && sha256sum -c --quiet SHA256SUMS) \
     && grep -q 'Flash Attention enabled' "$u/server-settings.log" && ! grep -q 'Flash Attention' "$u/server.log" && [ -f "$u/embed.log" ]; then
    pass "$side: a unit of evals is done whole: a talkative start first, then the measured one, 32 attempts, its sums hold"
  else
    fail "$side: a unit of evals is not done whole: $(tail -2 "$work/$side.txt" | tr '\n' ' ') $(head -2 "$out"/units/*/recompute.txt 2>/dev/null | tr '\n' ' ')"
  fi
  refused() {
    local name="$1" what="$2" reason="$3"
    if "$side" "$work/$side-$name.json" "$out-$name" >"$work/$side-$name.txt" 2>&1; then fail "$side: $what passes"
    elif compgen -G "$out-$name/units/*/done" >/dev/null || ! grep -rq -- "$reason" "$work/$side-$name.txt" "$out-$name/series.json"; then
      fail "$side: $what is not refused for that: $(tail -2 "$work/$side-$name.txt" | tr '\n' ' ')"
    else pass "$side: $what is refused"; fi
  }
  refused other "an embedding model that is not the one the release pins" "the release pins"
  refused silent "a server whose log is silent on its settings" "own log does not give"
  if compgen -G "$out-silent/units/*/evals.jsonl" >/dev/null; then fail "$side: the silent server was measured all the same"
  else pass "$side: the silent server was never measured"; fi
  if (unset RULE; "$side" "$work/$side-trial.json" "$out-trial") >"$work/$side-trial.txt" 2>&1 \
     && grep -q "^PASS  $trial_attempts attempts" "$out-trial/units/qwen3-32b-iq4xs/recompute.txt"; then
    pass "$side: the trial's rule runs whole, $trial_attempts attempts by metal-cuda/trial.json"
  else fail "$side: the trial's rule does not run: $(tail -2 "$work/$side-trial.txt" | tr '\n' ' ')"; fi
  refused broken "a model server that refuses every chat" "the evals did not finish"
  refused clock "a chat template that writes the date" "the evals' records are not whole"
done
if python3 -I -c '
import json, sys
m = json.load(open(sys.argv[1]))
sys.exit(any(a[a.index("--host") + 1] != "127.0.0.1" for a in (m["server_args"], m["embed_args"])))' "$work"/out-mac/units/*/manifest.json; then
  pass "mac: both servers listen on 127.0.0.1 alone"
else
  fail "mac: a server listens on more than 127.0.0.1, or the manifest does not say"
fi
for name in thinks quiet; do
  out="$work/out-mac-$name"
  if (unset RULE; mac "$work/mac-$name.json" "$out") >"$work/mac-$name.txt" 2>&1 && [ -f "$out/units/qwen3-32b-iq4xs/done" ] \
     && python3 -I -c '
import json, sys
a = json.load(open(sys.argv[1]))["plain_answer"]
sys.exit((a["thinking_characters"] > 0) != (sys.argv[2] == "thinks") or a["tokens"] != 20)' "$out/units/qwen3-32b-iq4xs/manifest.json" "$name"; then
    pass "mac: a unit on thinking runs whole when the model does as its plan says: $name"
  else fail "mac: a unit on thinking, $name: $(tail -2 "$work/mac-$name.txt" | tr '\n' ' ')"; fi
done
unlike() {
  local name="$1" what="$2" reason="$3" out="$work/out-mac-$1"
  if mac "$work/mac-$name.json" "$out" >"$work/mac-$name.txt" 2>&1; then fail "mac: $what is measured"
  elif compgen -G "$out/units/*/evals.jsonl" >/dev/null || ! grep -q -- "$reason" "$work/mac-$name.txt"; then
    fail "mac: $what is not refused for that, before the measurement: $(tail -2 "$work/mac-$name.txt" | tr '\n' ' ')"
  else pass "mac: $what is not measured"; fi
}
unlike thoughtless "a model that does not think where its plan says it does" "thinking is on, and the model did not think"
unlike unasked "a model that thinks where its plan says it does not" "thinking is off, and the model thought"
unlike aloud "a model whose thinking is left in its answer" "leaves the model's thinking in its answer"
unlike unsaid "a server whose log is silent on thinking" "own log does not say that thinking is on"
unlike mute "a server that does not answer the plain question" "did not answer a plain question"
mkdir "$work/tried" "$work/untried"
if mac "$work/mac-tried.json" "$work/tried/out" >"$work/tried.txt" 2>&1 && compgen -G "$work/tried/trial-*/units/*/done" >/dev/null \
   && [ -f "$work/tried/out/units/qwen3-32b-iq4xs/done" ] && [ "$(find "$work/tried/out" -mindepth 1 -maxdepth 1 | wc -l | tr -d ' ')" = 2 ]; then
  pass "mac: a series runs its trial first, and keeps the trial's records out of its own"
else fail "mac: a series and its trial: $(tail -2 "$work/tried.txt" | tr '\n' ' ')"; fi
if mac "$work/mac-untried.json" "$work/untried/out" >"$work/untried.txt" 2>&1; then fail "mac: a series ran after a trial that failed"
elif grep -q "its trial is not whole" "$work/untried.txt" && [ -z "$(ls "$work/untried/out/units")" ]; then pass "mac: a series does not start after a trial that failed"
else fail "mac: a trial that failed: $(tail -2 "$work/untried.txt" | tr '\n' ' ')"; fi
if [ -z "$(docker ps -aq --filter name=series-)" ]; then pass "station: no server is left running"
else fail "station: a server is left running"; fi
exit "$failed"
