#!/usr/bin/env python3
"""long_context_granite.py - the question on a long context asked of a second
model (ADR 11), from the record of each attempt, by the rule in
mac-questions/long-context-granite.json.

    long_context_granite.py context DIR
    long_context_granite.py unit DIR...
    long_context_granite.py table SERIES...

scripts/long_context.py says what each does, and does it, by this question's
rule. Of its own this file has three things: which plans are of this question,
the chat template a unit's server has to have read, so that the trial's model
speaks for the question's, and the published text's names of the model and of
the decision.
"""
import contextlib
import importlib.util
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import line2  # noqa: E402
import long_context as lc  # noqa: E402
import metal_cuda as mc  # noqa: E402

RULE_NAME = "mac-questions/long-context-granite.json"
spec = importlib.util.spec_from_file_location("long_context_granite_bench", os.path.join(ROOT, "mac-questions", "long_context_granite_bench.py"))
ours = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ours)
lc.bench = ours.bench
lc.RULE = RULE = ours.bench.load()
lc.TEXT = ours.bench.working_text(RULE)
lc.NAME = {s: RULE[s]["name"] for s in lc.SIDES}
theirs = {"side_wrong": lc.side_wrong, "table": lc.table}
# What the text of scripts/long_context.py says of its own question, and what
# is true of this one. Each has to be there once, or nothing is printed.
SAID = (("## Qwen3-14B, Q4_K_M: ", "## Granite 4.1 8B, Q4_K_M: "),
        ("by the rule of [ADR 9](../../../docs/decisions/0009-one-model-on-one-mac-with-much-or-little-read-before-the-question.md), which was committed before the first series of the question.",
         "by the rule of [ADR 11](../../../docs/decisions/0011-the-same-long-text-asked-of-a-second-model.md), which was committed before the first series of the question. It is the question of "
         "[ADR 9](../../../docs/decisions/0009-one-model-on-one-mac-with-much-or-little-read-before-the-question.md), asked there of Qwen3-14B, and that record says how the two answers are read together."))


def side_wrong(udir, side):
    got = line2.load(os.path.join(udir, "client.json"))["template"]["sha256"]
    return theirs["side_wrong"](udir, side) + (
        [] if got == RULE["template_sha256"] else ["the server did not read the chat template the rule names"])


def plan_side(sdir):
    """The side a series is of by the plan of its name, or None."""
    path = os.path.join(mc.PLANS["metal"], os.path.basename(os.path.normpath(sdir)) + ".json")
    plan = line2.load(path) if os.path.isfile(path) else {}
    if plan.get("rule") != RULE_NAME:
        return None
    return {lc.NAME[s]: s for s in lc.SIDES}.get(plan["units"][0].get("side"))


def renamed(text):
    for old, new in SAID:
        if text.count(old) != 1:
            raise SystemExit("FAIL  the text of scripts/long_context.py names its own question otherwise than this file expects: %s" % old[:60])
        text = text.replace(old, new)
    return text


def table(dirs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = theirs["table"](dirs)
    if code == 0:
        sys.stdout.write(renamed(out.getvalue()))
    return code


lc.side_wrong, lc.plan_side, lc.table = side_wrong, plan_side, table

if __name__ == "__main__":
    lc.__doc__ = __doc__
    sys.exit(lc.main(sys.argv[1:]))
