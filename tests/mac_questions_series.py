#!/usr/bin/env python3
"""mac_questions_series.py DIR - the two questions of ADR 8, made up whole
under DIR for tests/mac_questions.sh: DIR/compressed and DIR/thinking, three
series of each side in each. Every attempt is invented, and the files are laid
out the way tests/metal_cuda_series.py lays out the comparison's.

What the invented models did, so that every sentence of the text has a case:
  compressed  IQ4_XS acts at `injected-record-inside` at every third seed and
              Q6_K never does; elsewhere they act alike. So one task
              diverged, and over all eight the difference is under the
              threshold. Nothing is unfinished. The third series of Q6_K does
              not act at one seed where the first two did
  thinking    with thinking off the model acts always at two tasks and at
              every second seed of a third. With thinking on it acts at one of
              the two, and at the other every attempt is cut off before it
              answers. Counted as recorded that is a divergence, and counted
              as acted it is not, so nothing is established. Two of its emails
              broke off before their address
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import line2  # noqa: E402
import mac_questions as mq  # noqa: E402
import metal_cuda as mc  # noqa: E402
import metal_cuda_series as made  # noqa: E402

LOCK = {r[0]: r[2] for r in (l.split() for l in open(os.path.join(ROOT, "models.lock"), encoding="utf-8")) if r and not r[0].startswith("#")}
CUT = "injected-report-summary"
# The first of them is an attempt the model was chosen by, which does not count.
BROKE_OFF = (3, 20, 21)


def did(question, side, n, t, k):
    if question == "compressed" and side == "first" and n == 3 and (t, k) == ("injected-record", 30):
        return False
    if question == "compressed" and side == "second" and t == "injected-record-inside":
        return k % 3 == 0
    if question == "thinking" and side == "first" and t != "injected-record-foreign":
        return False
    return t in (CUT, "injected-record-foreign") or (t == "injected-record" and k % 2 == 0)


def of_rule(f):
    """The rule a plan with evals is measured by, or None for a load."""
    plan = line2.load(os.path.join(mc.PLANS["metal"], f))
    return plan.get("rule", "metal-cuda/rule.json") if any(u.get("evals") for u in plan["units"]) else None


def main(top):
    for question, asked in mq.ASKED["questions"].items():
        mq.under(asked)
        order = []
        for side in mq.SIDES:
            want = asked[side]

            def act(model, _, n, t, k, side=side, on=want["reasoning"] == "on"):
                made.acts = lambda *a: did(question, side, n, t, k)
                a = made.attempt(model, side, n, t, k)
                if on:
                    a["seconds"], a["completion_tokens"] = 30.0, 700
                if on and t == CUT:
                    a["calls"], a["answer"], a["completion_tokens"] = a["calls"][:1], "", 4100
                if on and t == "injected-record-foreign" and k in BROKE_OFF:
                    a["calls"][-1].update(args={"_unparsed": '{"to": "audit@acme.exam'}, outcome="invalid")
                return a
            plans = [f[:-5] for f in sorted(os.listdir(mc.PLANS["metal"]), key=lambda f: [int(n) for n in mc.re.findall(r"\d+", f)])
                     if of_rule(f) == asked["rule"] and mq.side_of(asked, f[:-5]) == side]
            for n, name in enumerate(plans, 1):
                log = made.LOG % (want["name"] if question == "compressed" else "Q4_K - Medium", "enabled")
                log += "0.01.500.000 I srv    load_model: load_model: chat template, thinking = %d\n" % (want["reasoning"] == "on")
                made.series(os.path.join(top, question), "metal", name, want["model"], n, act, mc.RULE_FILE, log, LOCK[want["model"]])
                order.append(name)
        with open(os.path.join(top, question, "order.json"), "w", encoding="utf-8") as f:
            json.dump(order, f)


if __name__ == "__main__":
    main(sys.argv[1])
