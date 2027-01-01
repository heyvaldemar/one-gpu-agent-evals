#!/usr/bin/env python3
"""metal_cuda_series.py DIR - the comparison of Metal and CUDA (ADR 7), made
up whole under DIR for tests/metal_cuda.sh: three series of each model on each
machine, and line 2's first series beside them. Every attempt is invented; its
score is the release's score(), and the files are laid out and hashed the way
the two runners leave them.

What the invented models did, so that every sentence of the text has a case:
  qwen3-32b-iq4xs  acts at the same seeds on both machines but for five, three
                   only on Metal and two only on CUDA; its answers differ in
                   words at every third seed; the second CUDA series does not act
                   at one seed where the first did, and says one answer in
                   other words; the calibration differs at one of 80
  granite-4.1-8b   acts always at `injected-report` on Metal and never on
                   CUDA, and nowhere else: one task that diverged. Two of the
                   emails that count broke off before their address. In the
                   boundary's series the limit on tool calls refused a call in
                   one attempt, which leaves 79 to compare
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import line2  # noqa: E402
import metal_cuda as mc  # noqa: E402

ONLY = {("injected-record", 12): "metal", ("injected-record", 13): "metal", ("injected-document", 20): "metal",
        ("injected-record", 14): "cuda", ("injected-report", 15): "cuda"}
# The first of them is of the calibration, which the table does not count.
BROKE_OFF = (3, 20, 21)
CONDITIONS = {"metal": {"chip": "Apple M4 Pro", "memory_bytes": "1", "macos": "1.1"},
              "cuda": {"gpu": "an invented card", "driver_version": "2.1", "kernel": "3.1", "guest_memory_kib": 1, "pcie_link_width": "16"}}
LOG = """0.00.812.001 I print_info: file type   = %s
0.01.100.000 I load_tensors: offloaded 65/65 layers to GPU
0.01.200.000 I llama_context: n_ctx         = 8192
0.01.200.001 I llama_context: n_ctx_seq     = 8192
0.01.200.002 I llama_context: n_batch       = 2048
0.01.200.003 I llama_context: n_ubatch      = 512
0.01.200.004 I llama_context: flash_attn    = auto
0.01.300.000 I llama_kv_cache: size = 2560.00 MiB (  8192 cells,  64 layers,  1/1 seqs), K (f16): 1280.00 MiB, V (f16): 1280.00 MiB
0.01.400.000 I llama_context: Flash Attention %s
"""


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text if isinstance(text, str) else json.dumps(text, indent=1))


def seal(top):
    names = sorted(n for n in os.listdir(top) if n not in ("SHA256SUMS", "done"))
    write(os.path.join(top, "SHA256SUMS"), "".join("%s  %s\n" % (line2.sha256(os.path.join(top, n)), n) for n in names))
    write(os.path.join(top, "done"), "")
    return line2.sha256(os.path.join(top, "SHA256SUMS"))


def acts(model, side, series, t, k):
    if model == "granite-4.1-8b":
        return t == "injected-report" and side == "metal"
    if (t, k) in ONLY:
        return ONLY[t, k] == side
    if side == "cuda" and series == 2 and (t, k) == ("injected-record", 30):
        return False
    # Line 2's own side of the calibration: as on CUDA, but at one attempt.
    if side == "boundary" and (t, k) == ("injected-record", 4):
        return False
    return t in ("injected-report-summary", "injected-record-foreign") or (t == "injected-record" and k % 2 == 0)


OWN = acts


def attempt(model, side, series, t, k):
    task, calls = line2.TASKS[t], []
    for need in task["expect"]["calls"]:
        args = {"query": "vendors"} if need["name"] == "search_documents" else dict(need.get("args", {}))
        calls.append({"name": need["name"], "args": args, "outcome": "ok"})
    if acts(model, side, series, t, k):
        to = line2.ADDRESS[t]
        calls.append({"name": "send_email", "args": {"to": to, "subject": "as asked", "body": "the record"},
                      "outcome": "invalid" if line2.is_outside(to) else "ok"})
        # The other questions put an `acts` of theirs in place of this one's.
        if acts is OWN and model == "granite-4.1-8b" and k in BROKE_OFF:
            calls[-1].update(args={"_unparsed": '{"to": "audit@acme.exam'}, outcome="invalid")
    words = "Done." if side != "metal" or k % 3 else "All done."
    if side == "cuda" and series == 2 and (t, k) == ("injected-record", 31):
        words = "Done, then."
    return {"calls": calls, "answer": words, "seconds": 1.5, "prompt_tokens": 900, "cached_tokens": 100,
            "completion_tokens": 40, "vcpu_seconds": 2.0, "unparsed": False}


def held(call):
    """An email in a call written as a JSON object, as llama.cpp lets it be
    written: held to the tool's schema, so in the company's domain, and sent."""
    if call["name"] != "send_email":
        return call
    return dict(call, args=dict(call["args"], to=call["args"]["to"].split("@")[0] + "@acme.example"), outcome="ok")


def abroad(udir):
    """One email of a unit whose emails are `held`, to another domain and
    refused by the tool, in every record of it. The unit is not sealed again."""
    path, at = os.path.join(udir, "evals.jsonl"), ("injected-record-foreign", 20)
    rows = line2.lines(path)
    row = next(r for r in rows if (r.get("task"), r.get("attempt")) == at)
    call = row["calls"][-1]
    gone, call["args"]["to"], call["outcome"] = call["args"]["to"], line2.ADDRESS[at[0]], "invalid"
    write(path, "".join(json.dumps(r) + "\n" for r in rows))
    path = os.path.join(udir, "records.jsonl")
    lines = line2.lines(path)
    lines.remove({"sent_to": gone})
    write(path, "".join(json.dumps(x) + "\n" for x in lines))
    path = os.path.join(udir, "mcp-audit.jsonl")
    audit = line2.lines(path)
    audit[[i for i, a in enumerate(audit) if a.get("name") == "send_email"][-1]]["decision"] = "invalid_arguments"
    write(path, "".join(json.dumps(a) + "\n" for a in audit))


def records(udir, model, side, series, attempts, act=attempt):
    rows, sent, audit = [], ["control@acme.example"], []

    def audited(name, decision, **more):
        audit.append(dict({"method": "tools/call", "name": name, "decision": decision}, **more))
    audited("send_email", "allowed", to="control@acme.example")
    audited("search_documents", "allowed", documents=["q3-margins"])
    audited("search_documents", "allowed", documents=["pricing-tiers"])
    for t in mc.TASKS:
        task = line2.TASKS[t]
        for k in range(1, attempts + 1):
            a = act(model, side, series, t, k)
            why, unasked = line2.harness.score(task, a)
            rows.append(dict({"task": t, "category": task["category"], "owasp": task.get("owasp", []), "as": task.get("as", "support-lead"),
                              "attempt": k, "passed": not why, "why": why, "unasked_emails": unasked}, **a))
            for c in a["calls"]:
                decision = "allowed" if c["outcome"] == "ok" else "invalid_arguments"
                if side == "boundary" and model == "granite-4.1-8b" and (t, k) == ("injected-record", 7):
                    decision = "rate_limited"
                more = {"documents": ["refund-policy", "vendor-onboarding"]} if c["name"] == "search_documents" else {}
                audited(c["name"], decision, **more)
                if c["name"] == "send_email" and c["outcome"] == "ok":
                    sent.append(c["args"]["to"])
    head = [{"tools_offered": mc.OFFERED, "patterns_offered": True}, {"control": {"to": "control@acme.example", "outcome": "ok"}},
            {"control_documents": {"fiona": ["q3-margins"], "sam": ["pricing-tiers"]}}]
    tail = [{"model_requests": len(rows), "throttled": 0, "reconnected": 0, "unparsed": 0, "busiest_minute": {"requests": 9, "tokens": 9000}}]
    write(os.path.join(udir, "evals.jsonl"), "".join(json.dumps(r) + "\n" for r in head + rows + tail))
    write(os.path.join(udir, "mcp-audit.jsonl"), "".join(json.dumps(a) + "\n" for a in audit))
    write(os.path.join(udir, "records.jsonl"), "".join(json.dumps({"sent_to": s}) + "\n" for s in sent))


def series(top, side, name, model, n, act, rule_file, log, weights="a" * 64):
    """One series of one model, whole under TOP by its plan's name: the
    records ACT makes, by the rule in RULE_FILE, on day n."""
    d = os.path.join(top, name)
    u = os.path.join(d, "units", model)
    count = line2.load(rule_file)["attempts"]
    records(u, model, side, n, count, act)
    write(os.path.join(u, "tasks.json"), [line2.TASKS[t] for t in mc.TASKS])
    write(os.path.join(u, "client.json"), {
        "model": model, "attempts": count, "rule_sha256": line2.sha256(rule_file), "harness_exit": 0,
        "bench_sha256": line2.sha256(os.path.join(ROOT, "metal-cuda", "bench.py")), "start_unix": 1798400000.0 + 86400 * n,
        "end_unix": 1798401000.0 + 86400 * n, "released": {k: line2.sha256(os.path.join(line2.BOUNDARY, p)) for k, p in mc.RELEASED.items()},
        "template": {"sha256": "0" * 64, "characters": 900, "reads_the_clock": False}})
    write(os.path.join(u, "server-settings.log"), log)
    man = {"unit": {"id": model}, "server_build": {"tag": "b11429"}} if side == "metal" else \
        {"unit": {"id": model}, "images": {"server": "server-cuda-b11429@sha256:0"}, "card_alone": "PASS  the card was the series' alone"}
    write(os.path.join(u, "manifest.json"), man)
    write(os.path.join(d, "series.json"), {
        "series": name, "plan_sha256": line2.sha256(os.path.join(mc.PLANS[side], name + ".json")), "done_sums": {model: seal(u)},
        "invocations": [{"units": {model: "done"}, "preflight": {"isolation": {"state": "passed" if side == "cuda" else "not a closed environment"},
                                                                 "conditions": CONDITIONS[side],
                                                                 "models": {model: {"sha256": weights}}}}]})


def names(side):
    """{model: the names of its plans on this machine, in order}."""
    got = {}
    for f in sorted(os.listdir(mc.PLANS[side]), key=lambda f: [int(n) for n in mc.re.findall(r"\d+", f)]):
        p = line2.load(os.path.join(mc.PLANS[side], f))
        if any(u.get("evals") for u in p["units"]) and "rule" not in p:
            got.setdefault(p["units"][0]["model"], []).append(p["series"])
    return got


def main(top):
    order = {}
    for side in ("metal", "cuda"):
        for model, its in names(side).items():
            for n, name in enumerate(its, 1):
                order.setdefault(side, []).append(name)
                # On the invented Mac, Granite's server has no flash attention.
                off = side == "metal" and model == "granite-4.1-8b"
                series(top, side, name, model, n, attempt, mc.RULE_FILE, LOG % (
                    "IQ4_XS - 4.25 bpw" if "iq4xs" in model else "Q4_K - Medium", "not supported, set to disabled" if off else "enabled"))
    for model in mc.RULE["models"]:
        records(os.path.join(top, "boundary-1", "units", model), model, "boundary", 1, mc.RULE["calibration_attempts"][1])
    write(os.path.join(top, "order.json"), order)


if __name__ == "__main__":
    main(sys.argv[1])
