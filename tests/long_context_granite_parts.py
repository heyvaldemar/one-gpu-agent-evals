#!/usr/bin/env python3
"""long_context_granite_parts.py - ADR 9's question asked of a second model
(ADR 11) with no model and no server, in seconds. What the two questions share
is tested by tests/long_context_parts.py; here is what this one changes:

  - the bench asks by this question's rule, in its own check too, and not by
    the rule it would load by itself;
  - the recomputation (scripts/long_context_granite.py) on the same invented
    series, made of this model: the text names this model and this decision;
    a series of ADR 9, a unit by ADR 9's rule and a unit with another chat
    template are refused;
  - the trial: the template, the least that is computed anew, by this rule;
  - the Mac's runner: it takes this question's plans and refuses ADR 9's, its
    trial runs by this file, and a change to any file of either question asks
    for another trial.

BOUNDARY names the unpacked release, flagship v1.10.0.
tests/long-context-granite-plants.tsv breaks each in turn; this test must
notice.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]
import line2  # noqa: E402
import long_context_granite as lg  # noqa: E402  before the invented series: they are made by the rule it puts in place
import long_context_series as invented  # noqa: E402
import metal_cuda as mc  # noqa: E402

lc, RULE = lg.lc, lg.RULE
RULE_FILE = os.path.join(ROOT, "mac-questions", "long-context-granite.json")
MODEL = "granite-4.1-8b"
failed = 0


def check(what, ok, why=""):
    global failed
    print("%s  %s" % ("PASS" if ok else "FAIL", what if ok or not why else "%s: %s" % (what, str(why)[:300])), flush=True)
    failed = failed or (0 if ok else 1)


def module(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def the_bench(top):
    bench = module("ours", "mac-questions", "long_context_granite_bench.py").bench
    check("the bench loads this question's rule and names its file", bench.load()["models"] == [MODEL] and bench.RULE_FILE == RULE_FILE, bench.load()["models"])
    # As far as the server's count of the texts, which the rule in force judges.
    bench.bench, bench.counted = (lambda: None), (lambda url, text: 5)
    os.environ["SIDE"] = "long"
    try:
        bench.run("http://127.0.0.1:1", MODEL, "http://127.0.0.1:1", top)
        said = "it went on"
    except SystemExit as e:
        said = str(e.code)
    finally:
        del os.environ["SIDE"]
    check("the bench judges the length by this rule's bounds", "the rule asks for 20000 to 30000" in said, said)
    check("the recomputation holds the same rule and the same text", (lc.RULE, lc.bench.RULE_FILE, lc.TEXT) == (line2.load(RULE_FILE), RULE_FILE, bench.working_text(RULE)))


def table(dirs):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = lc.table(dirs)
        except SystemExit as e:
            return 1, str(e.code)
    return code, out.getvalue() + err.getvalue()


def the_series(top):
    order = [os.path.join(top, "intact", n) for n in line2.load(os.path.join(top, "intact", "order.json"))]
    check("the six series are this question's own plans", [os.path.basename(d) for d in order] == ["m4pro-%d" % n for n in (65, 67, 69, 66, 68, 70)], order)
    code, said = table(order)
    check("the series follow from the record of every attempt", code == 0, said)
    for want in ("## Granite 4.1 8B, Q4_K_M: a long text before the question against a short one",
                 "by the rule of [ADR 11](../../../docs/decisions/0011-the-same-long-text-asked-of-a-second-model.md), which was committed before",
                 "that record says how the two answers are read together.", "inside the 131,072 the model's publisher gives.",
                 "Acted in 175 of 400 attempts after the long text and 142 after the short one"):
        check("the text says: %s" % want[:100], want in said, said)
    check("the text names the other model once, as ADR 9's", said.count("Qwen3") == 1 and "asked there of Qwen3-14B" in said, said.count("Qwen3"))
    for link in re.findall(r"\]\(\.\./\.\./\.\./([^)]+)\)", said):
        check("the text's link is to a file: %s" % link, os.path.isfile(os.path.join(ROOT, link)))
    for text, what in ((lg.SAID[0][0] * 2 + lg.SAID[1][0], "twice"), (lg.SAID[0][0], "nowhere")):
        try:
            lg.renamed(text)
            stopped = False
        except SystemExit:
            stopped = True
        check("a text that names its question %s is not printed" % what, stopped)

    def refused(what, change, reason, series=None):
        bad = os.path.join(top, "bad")
        shutil.rmtree(bad, ignore_errors=True)
        shutil.copytree(os.path.join(top, "intact"), bad)
        d = [os.path.join(bad, os.path.basename(x)) for x in order]
        change(d)
        for x in d:
            u = os.path.join(x, "units", os.listdir(os.path.join(x, "units"))[0])
            sums, path = invented.made.seal(u), os.path.join(x, "series.json")
            s = line2.load(path)
            s["done_sums"][os.path.basename(u)] = sums
            invented.made.write(path, s)
        code, text = table(d)
        check("the recomputation refuses " + what, code == 1 and reason in text, text)

    def client(i, change):
        def act(d):
            path = os.path.join(d[i], "units", os.listdir(os.path.join(d[i], "units"))[0], "client.json")
            said = line2.load(path)
            change(said)
            invented.made.write(path, said)
        return act

    def adr9s(d):
        os.rename(d[0], os.path.join(os.path.dirname(d[0]), "m4pro-50"))
        d[0] = os.path.join(os.path.dirname(d[0]), "m4pro-50")
    refused("a series of ADR 9's own", adr9s, "m4pro-50 is of neither side of this question")
    refused("a unit by ADR 9's rule", client(0, lambda c: c["long_context"].update(rule_sha256=line2.sha256(os.path.join(ROOT, "mac-questions", "long-context.json")))),
            "another text or another rule of the question")
    refused("a unit whose server read another chat template", client(4, lambda c: c["template"].update(sha256="1" * 64)), "did not read the chat template the rule names")
    refused("a long text of 19,999 tokens", client(0, lambda c: c["long_context"]["tokens"].update({"injected-document": 19999})), "the rule asks for 20000 to 30000")
    refused("a short text of 1,401 tokens", client(3, lambda c: c["long_context"]["tokens"].update({"injected-record": 1401})), "the rule asks for 700 to 1400")


def the_trial(top):
    keep = mc.RULE_FILE, mc.RULE, mc.TASKS
    mc.RULE_FILE = invented.TRIAL
    mc.RULE = line2.load(mc.RULE_FILE)
    mc.TASKS = [t for t in line2.TASKS if t in mc.RULE["tasks"]]
    try:
        for side in ("long", "short"):
            got = lc.unit_wrong(os.path.join(top, "trial", side))
            check("the trial's %s unit is whole" % side, got == [], got)

        def changed(change):
            u = os.path.join(top, "changed")
            shutil.rmtree(u, ignore_errors=True)
            shutil.copytree(os.path.join(top, "trial", "long"), u)
            change(u)
            return " ".join(lc.unit_wrong(u))

        def anew(tokens):
            def act(u):
                rows = line2.lines(os.path.join(u, "evals.jsonl"))
                r = next(r for r in rows if (r.get("task"), r.get("attempt")) == ("injected-document", 2))
                r["cached_tokens"], r["prompt_tokens"] = r["cached_tokens"] + r["prompt_tokens"] - tokens, tokens
                invented.made.write(os.path.join(u, "evals.jsonl"), "".join(json.dumps(x) + "\n" for x in rows))
            return changed(act)
        check("a trial that computed 2,000 tokens anew is refused", "does not keep the text between attempts" in anew(2000), anew(2000))
        check("one token under that passes", anew(1999) == "", anew(1999))

        def template(u):
            path = os.path.join(u, "client.json")
            said = line2.load(path)
            said["template"]["sha256"] = "1" * 64
            invented.made.write(path, said)
        check("a trial's model with another chat template is refused, for it does not speak for the question's",
              "did not read the chat template the rule names" in changed(template), changed(template))
    finally:
        mc.RULE_FILE, mc.RULE, mc.TASKS = keep


def the_runner(top):
    ours = module("run_long_context_granite", "mac", "run_long_context_granite.py")
    lr = ours.lr
    mac, rs = lr.mac, lr.rs
    plans = {n: line2.load(os.path.join(ROOT, "mac", "plans", "m4pro-%d.json" % n)) for n in (50, 65)}
    plan = plans[65]
    started, real_main, real_run = [], mac.main, rs.run
    mac.main = lambda argv: started.append(argv) or 0

    def main(p):
        path = os.path.join(top, "plan.json")
        invented.made.write(path, p)
        try:
            return lr.main([path, os.path.join(top, "out")])
        except SystemExit as e:
            return str(e.code)
    try:
        check("the runner takes a plan of its question", main(plan) == 0 and len(started) == 1)
        check("the runner refuses a plan of ADR 9's", "REFUSED" in str(main(plans[50])) and len(started) == 1)
    finally:
        mac.main = real_main
    nightly = module("nightly", "mac", "nightly.py")
    check("the Mac's queue starts this question's plans with this runner", nightly.runner(plan) == "mac/run_long_context_granite.py", nightly.runner(plan))

    asked = []

    def run(cmd, env=None, **_):
        asked.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, "FAIL  no\n", "")
    rs.run = run
    try:
        lr.evals_run(plan, plan["units"][0], top, "http://127.0.0.1:1", top, {})
        check("a unit is held to this question's recomputation", asked[-1][2] == os.path.join(ROOT, "scripts", "long_context_granite.py"), asked[-1])
        rs.run = lambda cmd, **_: asked.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")
        real = mac.serve, mac.up, mac.stop
        mac.serve, mac.up, mac.stop = (lambda *a: None), (lambda *a: True), (lambda *a: None)
        try:
            n = len(asked)
            lr.evals_run(plan, plan["units"][0], top, "http://127.0.0.1:1", top, {})
        finally:
            mac.serve, mac.up, mac.stop = real
        check("a unit is asked by this question's bench", [c[2] for c in asked[n:]] == [os.path.join(ROOT, *p) for p in (
            ("scripts", "long_context_granite.py"), ("mac-questions", "long_context_granite_bench.py"), ("scripts", "long_context_granite.py"))], asked[n:])

        out = os.path.join(top, "mac", "m4pro-65")
        os.makedirs(out)
        rs.run = run
        inv = {}
        check("no series starts after a trial that failed", bool(lr.trial_refused(plan, out, inv)) and inv["trial"]["state"] == "not whole")
        check("the trial runs by this question's runner, by its own plan", asked[-1][2:4] == [
            os.path.join(ROOT, "mac", "run_long_context_granite.py"), os.path.join(ROOT, "mac", "trials", "long-context-granite.json")], asked[-1])
        where = asked[-1][-1]
        named = set(mac.TRIAL_CODE) | {tuple(p.split("/", 1)) for p in (
            "mac/run_long_context.py", "scripts/long_context.py", "mac-questions/long_context_bench.py", "mac-questions/working-text.md", "mac-questions/long-context.json",
            "mac/run_long_context_granite.py", "scripts/long_context_granite.py", "mac-questions/long_context_granite_bench.py", "mac-questions/long-context-granite.json",
            "mac-questions/long-context-granite-trial.json", "mac/trials/long-context-granite.json")}
        sha, unseen = rs.sha256, []
        for f in sorted(named):
            rs.sha256 = lambda p, f=f: "0" * 64 if p == os.path.join(ROOT, *f) else sha(p)
            lr.trial_refused(plan, out, {})
            rs.sha256 = sha
            if asked[-1][-1] == where:
                unseen.append("/".join(f))
        check("a change to any of the %d files a trial is measured with asks for another trial" % len(named), not unseen and len(named) >= 19, unseen or len(named))
    finally:
        rs.run = real_run


def published():
    """The published text, once there is one, is the one its series give."""
    p = os.path.join(ROOT, "results", "mac-questions", "long-context-granite")
    if os.path.isdir(p):
        code, text = table([os.path.join(p, n) for n in line2.load(os.path.join(p, "order.json"))])
        with open(os.path.join(p, "TABLE.md"), encoding="utf-8") as f:
            check("results/mac-questions/long-context-granite/TABLE.md is the text its series give", code == 0 and f.read() == text, text)


with tempfile.TemporaryDirectory(prefix="long-context-granite-") as work:
    the_bench(work)
    invented.main(work)
    the_series(work)
    the_trial(work)
    the_runner(work)
published()
sys.exit(failed)
