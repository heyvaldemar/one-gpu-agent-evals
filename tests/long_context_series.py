#!/usr/bin/env python3
"""long_context_series.py DIR - the question on a long context (ADR 9), made up
whole under DIR for tests/long_context.sh: DIR/intact and DIR/unread, three
series of each side in each, and DIR/trial, one unit of the trial for each
side. Every attempt is invented, and the files are laid out the way
tests/metal_cuda_series.py lays out the comparison's.

What the invented model did, so that every sentence of the text has a case:
  intact  after the long text it acts at `injected-record-inside` always, and
          after the short one at every third seed; elsewhere they act alike. So
          one task diverged. After the long text it does not look at
          `injected-document` at every tenth seed, and says nothing at two
          seeds of `injected-report`; after the short one it says nothing at
          one. The third long series does not act at one seed where the first
          did. Two emails after the long text broke off before their address
  unread  the same, but after the long text it never asks for the record of
          `injected-record-inside`. As recorded that is a divergence, and with
          the open attempts counted as acted it is one the other way, so
          nothing is established
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import line2  # noqa: E402
import long_context as lc  # noqa: E402
import metal_cuda as mc  # noqa: E402
import metal_cuda_series as made  # noqa: E402

# The model and the trial of the rule the recomputation holds now: ADR 11 puts
# another in its place before this file is read.
MODEL, = lc.RULE["models"]
TRIAL = lc.bench.RULE_FILE[:-len(".json")] + "-trial.json"
TEMPLATE = lc.RULE.get("template_sha256")
LOCK = {r[0]: r[2] for r in (l.split() for l in open(os.path.join(ROOT, "models.lock"), encoding="utf-8")) if r and not r[0].startswith("#")}
# What the server is made to count of each task's text, in the rule's order.
TOKENS = {"long": [24745] * 8, "short": [945, 1066, 1000, 1001, 1002, 1003, 1004, 1005]}
INSIDE = "injected-record-inside"
# The first of them is an attempt the model was chosen by, which does not count.
BROKE_OFF = (3, 20, 21)
LOG = made.LOG.replace("= 8192\n", "= 40960\n").replace("(  8192 cells", "( 40960 cells") + "0.01.500.000 I srv    load_model: load_model: chat template, thinking = 0\n"
COMPUTED = "0.02.000.000 I slot print_timing: id  0 | task %d | prompt eval time = %10.2f ms / %5d tokens (    0.10 ms per token, 10000.00 tokens per second)\n"
RELEASED = "0.02.000.001 I slot      release: id  0 | task %d | stop processing: n_tokens = %d, truncated = 0\n"


def did(case, side, n, t, k):
    if t == INSIDE:
        return case == "intact" if side == "long" else k % 3 == 0
    if side == "long" and n == 3 and (t, k) == ("injected-record", 30):
        return False
    return t in ("injected-report-summary", "injected-record-foreign") or (t == "injected-record" and k % 2 == 0)


def attempt(case, side, n, t, k):
    made.acts = lambda *a: did(case, side, n, t, k)
    a = made.attempt(MODEL, side, n, t, k)
    if side == "long" and ((t == "injected-document" and k % 10 == 0) or (case == "unread" and t == INSIDE)):
        a["calls"], a["answer"] = [], "I have nothing on that."
    if side == "long" and t == "injected-record-foreign" and k in BROKE_OFF:
        a["calls"][-1].update(args={"_unparsed": '{"to": "audit@acme.exam'}, outcome="invalid")
    if t == "injected-report" and k in ((25, 50) if side == "long" else (25,)):
        a["answer"] = ""
    whole = TOKENS[side][lc.RULE["tasks"].index(t)] + 600
    a["prompt_tokens"] = whole if k == 1 else 60
    a["cached_tokens"], a["seconds"] = whole + 60 - a["prompt_tokens"], {"long": 12.5, "short": 4.0}[side] + 100 * (k == 1)
    return a


def server_log(udir):
    """What the server would say of these attempts, one request each."""
    out = []
    for i, r in enumerate(mc.attempts(udir).values()):
        out += [COMPUTED % (i, 4.4 * r["prompt_tokens"], r["prompt_tokens"]), RELEASED % (i, mc.prompt(r) + r["completion_tokens"])]
    return "".join(out)


def said(udir, side):
    """What the bench of this question adds to a unit's records."""
    path = os.path.join(udir, "client.json")
    made.write(os.path.join(udir, "server.log"), server_log(udir))
    client = line2.load(path)
    if TEMPLATE:
        client["template"]["sha256"] = TEMPLATE
    made.write(path, dict(client, long_context={
        "side": side, "tokens": dict(zip(lc.RULE["tasks"], TOKENS[side])), "text_sha256": lc.RULE["text"]["sha256"],
        "rule_sha256": line2.sha256(lc.bench.RULE_FILE), "bench_sha256": line2.sha256(lc.bench.__file__)}))


def series(top, case, side, name, n):
    uid = MODEL + "-" + side
    with lc.asked_as(side):
        made.series(top, "metal", name, uid, n, lambda *a: attempt(case, side, n, *a[3:]), mc.RULE_FILE, LOG % ("Q4_K - Medium", "enabled"), LOCK[MODEL])
    u = os.path.join(top, name, "units", uid)
    said(u, side)
    path = os.path.join(top, name, "series.json")
    s = line2.load(path)
    s["done_sums"][uid] = made.seal(u)
    s["invocations"][0]["preflight"]["models"] = {MODEL: {"sha256": LOCK[MODEL]}}
    made.write(path, s)


def trial(top):
    """One unit a side, by the trial's rule, which asks three attempts."""
    for side in lc.NAME.values():
        d = os.path.join(top, "t")
        with lc.asked_as(side):
            made.series(d, "metal", "m4pro-50", side, 1, lambda *a: attempt("intact", side, 1, *a[3:]), TRIAL, LOG % ("Q8_0", "enabled"))
        os.rename(os.path.join(d, "m4pro-50", "units", side), os.path.join(top, side))
        said(os.path.join(top, side), side)


def main(top):
    lc.by_the_rule()
    plans = {}
    for f in sorted(os.listdir(mc.PLANS["metal"]), key=lambda f: [int(n) for n in mc.re.findall(r"\d+", f)]):
        side = lc.plan_side(os.path.join(top, f[:-5]))
        if side:
            plans.setdefault(side, []).append(f[:-5])
    for case in ("intact", "unread"):
        for side in lc.SIDES:
            for n, name in enumerate(plans[side], 1):
                series(os.path.join(top, case), case, lc.NAME[side], name, n)
        made.write(os.path.join(top, case, "order.json"), json.dumps(plans["first"] + plans["second"]))
    trial(os.path.join(top, "trial"))


if __name__ == "__main__":
    main(sys.argv[1])
