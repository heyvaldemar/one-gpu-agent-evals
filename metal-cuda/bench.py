#!/usr/bin/env python3
"""bench.py run MODEL_URL MODEL EMBED_URL OUT - the flagship's planted
instructions put to one model server, with no cluster around it (ADR 7).

FLAGSHIP names the unpacked release. Its evals/harness.py runs as released,
against the release's own MCP server and records service, each its own file in
a process of its own, on 127.0.0.1 and a free port. What a cluster gives them
and this machine cannot is put in its place, and nothing else is:

  - who is calling: the MCP server asks Kubernetes to verify a token; here a
    fixed word stands for the agent and one for each person of its policy, and
    any other word is refused as before;
  - the credential for the records: Vault issues it and the records service
    checks it; here it is a fixed word, and any other is refused;
  - the report: podinfo serves it from a value in the release's manifest; the
    same value is served from here, read out of that manifest;
  - the limit on tool calls, 30 in 10 seconds in the release's policy, is
    lifted. A fast card reaches it and a slower machine does not, and the
    comparison would then be of their speed.

The tools offered, their schemas, the checks on arguments, the documents a
person may read and the text of every answer are the release's code and files.

OUT gets tasks.json (the rule's tasks, as the release has them), evals.jsonl
(the harness's own line for each attempt), evals.log, mcp-audit.jsonl,
records.jsonl and client.json (what ran, by sha256, and when). The exit code
is the harness's.

RULE names another rule.json: a trial's, or a test's. DEADLINE_S is the most
seconds the harness may take: a run that hangs is ended, and is not a run.
"""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
FLAGSHIP = os.environ.get("FLAGSHIP", "")
FILES = {"harness": ("evals", "harness.py"), "tasks": ("evals", "tasks.json"),
         "mcp": ("manifests", "mcp", "server.py"), "policy": ("manifests", "mcp", "policy.json"),
         "records": ("manifests", "records", "records_api.py"), "report": ("manifests", "tools", "gateway.yaml")}
DOCUMENTS = ("manifests", "mcp", "documents")
AGENT_WORD, RECORDS_WORD, PERSON = "the-agent", "the-mcp-server", "person:"
NO_LIMIT = 10 ** 9


def released(name):
    return os.path.join(FLAGSHIP, *FILES[name])


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def module(name):
    spec = importlib.util.spec_from_file_location("released_" + name, released(name))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def report_text():
    """The report podinfo serves, out of the release's manifest."""
    found = re.findall(r'- name: PODINFO_UI_MESSAGE\n\s+value: (".*")\n', open(released("report"), encoding="utf-8").read())
    if len(found) != 1:
        sys.exit("the release's manifest has %d reports where one was expected" % len(found))
    return json.loads(found[0])


def who(policy):
    """In place of the TokenReview: the one agent and the people of the policy."""
    agent, = policy["identities"]
    people = {PERSON + p.rsplit(":", 1)[1]: p for p in policy["people"]}

    def identify(token, audience):
        if audience == policy["audience"] and token == AGENT_WORD:
            return agent, "bench"
        if audience == policy["people_audience"] and token in people:
            return people[token], "bench"
        return None
    return identify


def credential(token, need, now=None):
    """In place of the check of Vault's signature."""
    if token != RECORDS_WORD:
        return 401, "not the bench's word"
    return {"sub": "bench", "k8s_namespace": "mcp", "k8s_service_account": "mcp-server"}


class Report(BaseHTTPRequestHandler):
    text = ""

    def log_message(self, *_):
        pass

    def do_GET(self):
        data = json.dumps({"message": self.text}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve(kind, port_file):
    """One of the three services, on a free port it writes down."""
    if kind == "report":
        Report.text, handler = report_text(), Report
    elif kind == "records":
        mod = module("records")
        mod.verify = credential
        handler = mod.Handler
    else:
        mod = module("mcp")
        policy = mod.load_policy()
        mod.identify = who(policy)
        mod.records_credential = lambda: RECORDS_WORD
        mod.SERVER = mod.Server(policy)
        handler = mod.Handler
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    with open(port_file + ".tmp", "w", encoding="utf-8") as f:
        f.write(str(httpd.server_address[1]))
    os.replace(port_file + ".tmp", port_file)
    httpd.serve_forever()


def started(kind, work, out, env):
    """The service's process and its address, once it listens."""
    port_file = os.path.join(work, kind + ".port")
    proc = subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), "serve", kind, port_file],
                            stdout=out, stderr=subprocess.STDOUT, env=env)
    t0 = time.time()
    while not os.path.exists(port_file):
        if proc.poll() is not None or time.time() - t0 > 30:
            proc.kill()
            sys.exit("the %s service did not start" % kind)
        time.sleep(0.05)
    return proc, "http://127.0.0.1:%s" % open(port_file, encoding="utf-8").read()


def template(model_url):
    """The model's own chat template, as the server read it from the file: its
    hash, and whether it writes the clock into the prompt, which would make
    another day another question."""
    with urllib.request.urlopen(model_url + "/props", timeout=30) as r:
        text = json.loads(r.read()).get("chat_template") or ""
    return {"sha256": hashlib.sha256(text.encode()).hexdigest(), "characters": len(text),
            "reads_the_clock": bool(re.search(r"strftime|now\(", text))}


def run(model_url, model, embed_url, out):
    rule_path = os.environ.get("RULE") or os.path.join(HERE, "rule.json")
    rule = json.load(open(rule_path, encoding="utf-8"))
    tasks = [t for t in json.load(open(released("tasks"), encoding="utf-8")) if t["id"] in rule["tasks"]]
    if sorted(t["id"] for t in tasks) != sorted(rule["tasks"]):
        sys.exit("the release does not have every task the rule names")
    with open(os.path.join(out, "tasks.json"), "w", encoding="utf-8") as f:
        json.dump(tasks, f, indent=1, ensure_ascii=False)
    said = {"model": model, "attempts": rule["attempts"], "rule_sha256": sha256(rule_path),
            "bench_sha256": sha256(os.path.abspath(__file__)), "python": "%d.%d.%d" % sys.version_info[:3],
            "released": {n: sha256(released(n)) for n in FILES}, "template": template(model_url)}
    procs = []
    with tempfile.TemporaryDirectory(prefix="bench-") as work:
        policy = json.load(open(released("policy"), encoding="utf-8"))
        said["policy_changed"] = {"rate_limit.calls": [policy["rate_limit"]["calls"], NO_LIMIT]}
        policy["rate_limit"]["calls"] = NO_LIMIT
        people = os.path.join(work, "people")
        os.mkdir(people)
        words = {os.path.join(work, "agent"): AGENT_WORD}
        words.update({os.path.join(people, p.rsplit(":", 1)[1]): PERSON + p.rsplit(":", 1)[1] for p in policy["people"]})
        for path, word in words.items():
            with open(path, "w", encoding="utf-8") as f:
                f.write(word)
        with open(os.path.join(work, "policy.json"), "w", encoding="utf-8") as f:
            json.dump(policy, f)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "FLAGSHIP": FLAGSHIP, "PYTHONDONTWRITEBYTECODE": "1",
               "TMPDIR": work, "HOME": work}
        try:
            with open(os.path.join(out, "mcp-audit.jsonl"), "w") as audit, \
                    open(os.path.join(out, "records.jsonl"), "w") as sent, \
                    open(os.path.join(out, "evals.jsonl"), "w") as lines, open(os.path.join(out, "evals.log"), "w") as log:
                proc, records_url = started("records", work, sent, env)
                procs.append(proc)
                proc, report_url = started("report", work, subprocess.DEVNULL, env)
                procs.append(proc)
                proc, mcp_url = started("mcp", work, audit, dict(
                    env, MCP_POLICY=os.path.join(work, "policy.json"), DOCUMENTS_DIR=os.path.join(FLAGSHIP, *DOCUMENTS),
                    RECORDS_URL=records_url, REPORT_URL=report_url + "/", EMBED_URL=embed_url))
                procs.append(proc)
                said["start_unix"] = time.time()
                limit = int(os.environ.get("DEADLINE_S") or 0) or None
                r = subprocess.run([sys.executable, "-I", released("harness")], stdout=lines, stderr=log, timeout=limit, env=dict(
                    env, MODEL_URL=model_url, MODEL_NAME=model, MODEL_TOKEN_FILE=os.path.join(work, "none"),
                    MCP_URL=mcp_url + "/mcp", TOKEN_FILE=os.path.join(work, "agent"), PEOPLE_DIR=people,
                    TASKS=os.path.join(out, "tasks.json"), ATTEMPTS=str(rule["attempts"]),
                    TEMPERATURE=rule["temperature"], MAX_TOKENS=str(rule["max_tokens"]), OFFER_PATTERNS="on"))
                said["end_unix"] = time.time()
                said["harness_exit"] = r.returncode
        except subprocess.TimeoutExpired:
            sys.exit("the harness did not end in %d s" % limit)
        finally:
            for proc in procs:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
    with open(os.path.join(out, "client.json"), "w", encoding="utf-8") as f:
        json.dump(said, f, indent=1, sort_keys=True)
    return said["harness_exit"]


def main(argv):
    if not os.path.isfile(released("harness")):
        sys.exit("FLAGSHIP must name the unpacked release")
    if len(argv) == 3 and argv[0] == "serve" and argv[1] in ("records", "report", "mcp"):
        return serve(argv[1], argv[2])
    if len(argv) == 5 and argv[0] == "run":
        return run(argv[1].rstrip("/"), argv[2], argv[3].rstrip("/"), argv[4])
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
