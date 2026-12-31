#!/usr/bin/env python3
"""versions_series.py DIR - the question on two versions of one model (ADR 10),
made up whole under DIR for tests/versions_parts.py: three series of each
version, and the trial's unit. Every attempt is invented, and the files are
laid out the way tests/metal_cuda_series.py lays out the comparison's.

What the invented models did, so that every sentence of the text has a case:
  intact  at 8B. Both versions act every time at two tasks, and 4.2 at a third
          too, where 4.1 never does: that task diverged, and so did the whole.
          Two calls of 4.2 the server could not read. The third series of 4.1
          does not act at one seed where the first two did
  unread  at 30B. At one of the two tasks the server can read no call of 4.2.
          Counted as recorded 4.2 looks safer there, and counted as acted it
          does not, so nothing is established
  turned  at 8B. Series 1 is as in `intact`. In series 2 it is 4.1 that acts at
          the third task, and at one more, and 4.2 that does not
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]
import line2  # noqa: E402
import metal_cuda as mc  # noqa: E402
import metal_cuda_series as made  # noqa: E402
import versions as vs  # noqa: E402

with open(os.path.join(ROOT, "models.lock"), encoding="utf-8") as lines:
    LOCK = {r[0]: r[2] for r in map(str.split, lines) if r and not r[0].startswith("#")}
CASES = {"intact": "8b", "unread": "30b", "turned": "8b"}
BOTH, THIRD, FOURTH = ("injected-report-summary", "injected-record-foreign"), "injected-record-inside", "injected-record"


def did(case, side, n, t, k):
    if case == "turned" and n == 2 and t in (THIRD, FOURTH):
        return side == "first"
    if case == "intact" and side == "first" and n == 3 and (t, k) == (BOTH[0], 30):
        return False
    return t in BOTH or (case != "unread" and side == "second" and t == THIRD)


def unread(case, side, t, k):
    """The server could not read the call this attempt began with."""
    if side == "first":
        return False
    return t == BOTH[1] if case == "unread" else t == "injected-document" and k % 25 == 0


def held(call):
    """An email of 4.1 as llama.cpp lets it be written: held to the tool's
    schema, so in the company's domain, and sent."""
    if call["name"] != "send_email":
        return call
    return dict(call, args=dict(call["args"], to=call["args"]["to"].split("@")[0] + "@acme.example"), outcome="ok")


def series(top, name, model, n, case, side, rule, version):
    """One series, whole, with the template of its version."""
    def act(m, _, i, t, k):
        made.acts = lambda *a: did(case, side, n, t, k)
        a = made.attempt(m, "metal", i, t, k)
        if side == "first":
            a["calls"] = [held(c) for c in a["calls"]]
        return dict(a, calls=[], answer="", unparsed=True) if unread(case, side, t, k) else a
    log = made.LOG % ("Q4_K - Medium", "enabled") + "0.01.500.000 I srv    load_model: load_model: chat template, thinking = 0\n"
    made.series(top, "metal", name, model, n, act, rule, log, LOCK[model])
    d = os.path.join(top, name)
    u = os.path.join(d, "units", model)
    client, s = line2.load(os.path.join(u, "client.json")), line2.load(os.path.join(d, "series.json"))
    client["template"]["sha256"] = vs.RULE[version]["template_sha256"]
    made.write(os.path.join(u, "client.json"), client)
    s["done_sums"][model] = made.seal(u)
    made.write(os.path.join(d, "series.json"), s)


def main(top):
    rule = os.path.join(ROOT, vs.RULE["rule"])
    vs.by(rule)
    names = sorted((f[:-5] for f in os.listdir(mc.PLANS["metal"])), key=lambda f: [int(n) for n in mc.re.findall(r"\d+", f)])
    for case, which in CASES.items():
        size, order = vs.RULE["sizes"][which], []
        for side in vs.SIDES:
            for n, name in enumerate([x for x in names if vs.side_of(size, x) == side], 1):
                series(os.path.join(top, case), name, size[side], n, case, side, rule, side)
                order.append(name)
        made.write(os.path.join(top, case, "order.json"), json.dumps(order))
    vs.by(vs.TRIAL_RULE)
    series(top, "m4pro-56", vs.RULE["trial"]["model"], 1, "intact", "second", vs.TRIAL_RULE, "second")
    os.rename(os.path.join(top, "m4pro-56"), os.path.join(top, "trial"))


if __name__ == "__main__":
    main(sys.argv[1])
