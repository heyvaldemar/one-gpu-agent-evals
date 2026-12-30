#!/usr/bin/env python3
"""agents_parts.py - how many agents one machine holds, and an hour on the card
(ADR 12, scripts/agents.py), with no model and no server, in seconds, on
invented series of the plans in this repository:

  - what the text says of each invented model, one for every way a number can
    be held or not, on both machines;
  - one copy for each way a series can be wrong, refused for the reason named.

What makes a level's aggregates follow from its calls is scripts/recompute.py's,
and tests/recompute.sh breaks it; here one break shows that it is asked.
FLAGSHIP names the unpacked release, flagship v1.9.0. tests/agents-plants.tsv
breaks the recomputation in turn; this test must notice each.

Of the twenty invented steps at one number of agents twelve take half a second
and the others one time, so that p95 is that time and the median is not:
  qwen3-4b        under the limit at every number tried
  qwen3-8b        5 seconds to the dot at 48, which is held; at 64 one series of
                  three is 4 thousandths of a second over, which is not
  qwen3-14b       over from 32 on
  granite-4.1-3b  under everywhere, with one failed call of one series at 32
  granite-4.1-8b  over at 16 alone: what is held at 24 no longer counts
  gpt-oss-20b     over at 8 already
An hour: gpt-oss-20b answers 95 calls in the last ten minutes for 100 in the
first, just enough, and Qwen3-14B 94 in its last series.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import agents as ag  # noqa: E402

failed = 0


def check(what, ok, why=""):
    global failed
    print("%s  %s" % ("PASS" if ok else "FAIL", what if ok or not why else "%s: %s" % (what, str(why)[:300])), flush=True)
    failed = failed or (0 if ok else 1)


def write(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(value if isinstance(value, str) else json.dumps(value, indent=1))


def seconds(model, c, n):
    if model == "qwen3-8b" and c == 48:
        return 5.0
    if model == "qwen3-8b" and c == 64:
        return 5.004 if n == 2 else 4.9
    over = {"qwen3-14b": c >= 32, "granite-4.1-8b": c == 16, "gpt-oss-20b": True}.get(model, False)
    return 6.0 + c / 100 if over else 1.0 + c / 100


def the_calls(which, model, c, n):
    """[(start, seconds, answered)] of one level."""
    if which == "agents":
        return [(i, 0.5 if i < 12 else seconds(model, c, n), not (model == "granite-4.1-3b" and c == 32 and n == 3 and i == 0)) for i in range(20)]
    last = 94 if model == "qwen3-14b" and n == 3 else 95
    # The last but one ends as the hour does, and the last after it.
    return [(6 * i, 2.0, True) for i in range(100)] + [(900, 2.0, True)] + [(3001 + 6 * i, 2.0, True) for i in range(last - 1)] + [(3598, 2.0, True), (3599, 2.0, True)]


def reseal(udir):
    names = sorted(x for x in os.listdir(udir) if x not in ("SHA256SUMS", "done"))
    write(os.path.join(udir, "SHA256SUMS"), "".join("%s  %s\n" % (hashlib.sha256(open(os.path.join(udir, x), "rb").read()).hexdigest(), x) for x in names))
    return ag.sha256(udir, "SHA256SUMS")


def series(top, which, machine, name, n):
    path = os.path.join(ag.PLANS[machine], name + ".json")
    plan, sums = ag.load(path), {}
    for u in plan["units"]:
        d, i, levels = os.path.join(top, name, "units", u["id"]), 0, []
        rows = [{"type": "start", "levels": u["levels"], "min_seconds": u["min_seconds"], "requests": 1, "requests_sha256": "a" * 64}]
        for c in u["levels"]:
            done, wall = [], float(u["min_seconds"]) + 1.5
            for at, s, ok in the_calls(which, u["model"], c, n):
                i += 1
                done.append({"type": "call", "i": i, "level": c, "seed": i, "start_unix": 1000.0 + at, "s": s, "ok": ok, "prompt": 600 + c if ok else None,
                             "completion": 20 if ok else None, "error": None if ok else "HTTPError"})
            rows += done + [{"type": "level", "concurrency": c, "calls": len(done), "wall_s": wall, "min_seconds": u["min_seconds"]}]
            levels.append(ag.rc.aggregate(c, wall, done))
        write(os.path.join(d, "calls.jsonl"), "".join(json.dumps(r) + "\n" for r in rows + [{"type": "end"}]))
        write(os.path.join(d, "capacity.json"), {"server": {}, "requests": 1, "min_seconds": float(u["min_seconds"]), "levels": levels})
        write(os.path.join(d, "manifest.json"), dict({"unit": u, "started": "2027-01-0%dT05:00:00Z" % (n + 1), "requests_sha256": "a" * 64},
                                                     **({"card_alone": "PASS  invented"} if machine == "workstation" else {})))
        sums[u["id"]] = reseal(d)
        write(os.path.join(d, "done"), "")
    write(os.path.join(top, name, "series.json"), {"plan_sha256": ag.sha256(path), "invocations": [], "done_sums": sums})
    return os.path.join(top, name)


def said(which, dirs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = ag.table(which, dirs)
    return code, out.getvalue()


SAYS = {
    ("agents", "workstation"): """Measured on a workstation with an RTX 4090, series agents-1, agents-2, agents-3, each unit whole
which was committed before the first of them.
Each level was held for 240 seconds.
| qwen3-4b | 96 or more | not reached | 1.96 s (1.96 s-1.96 s) | 5.0 (5.0-5.0) | none | 0 of 420 |
| qwen3-8b | 48 | 64 | 5.00 s (5.00 s-5.00 s) | 5.0 (5.0-5.0) | 4.90 s (4.90 s-5.00 s) | 0 of 420 |
| qwen3-14b | 24 | 32 | 1.24 s (1.24 s-1.24 s) | 5.0 (5.0-5.0) | 6.32 s (6.32 s-6.32 s) | 0 of 420 |
| granite-4.1-3b | 24 | 32 | 1.24 s (1.24 s-1.24 s) | 5.0 (5.0-5.0) | 1.32 s (1.32 s-1.32 s) | 1 of 420 |
| granite-4.1-8b | 8 | 16 | 1.08 s (1.08 s-1.08 s) | 5.0 (5.0-5.0) | 6.16 s (6.16 s-6.16 s) | 0 of 420 |
| gpt-oss-20b | fewer than 8 | 8 | none | none | 6.08 s (6.08 s-6.08 s) | 0 of 420 |
| p95 for one step, by the number of agents | 8 | 16 | 24 | 32 | 48 | 64 | 96 |
The limit is 5 seconds. A step here read 608 to 696 tokens on average.
the server works on 8 steps at a time, of 8192 tokens at most.""",
    ("agents", "mac"): """Measured on a MacBook Pro with an M4 Pro, series m4pro-71, m4pro-72, m4pro-73, each unit whole
| granite-4.1-3b | 24 | 32 |
| qwen3-4b | 40 or more | not reached |
| granite-4.1-8b | 8 | 16 |
| p95 for one step, by the number of agents | 8 | 16 | 24 | 32 | 40 |""",
    ("hour", "workstation"): """8 agents for an hour. A model kept its pace when the last 10 minutes answered at least 95% as many calls as the first 10 in every series, with no failed call.
Each level was held for 3600 seconds.
| gpt-oss-20b | yes | 10.0 (10.0-10.0) | 9.5 (9.5-9.5) | 95.0% (95.0%-95.0%) | 0 of 591 |
| qwen3-14b | no | 10.0 (10.0-10.0) | 9.5 (9.4-9.5) | 95.0% (94.0%-95.0%) | 0 of 590 |""",
}


def main(top):
    made = {}
    for which, machine in SAYS:
        names = ag.RULE[which]["machines"][machine]["plans"]
        made[which, machine] = [series(os.path.join(top, which + "-" + machine), which, machine, x, n) for n, x in enumerate(names, 1)]
        code, text = said(which, made[which, machine])
        check("%s on the %s: the series follow from the record of every call" % (which, machine), code == 0, text)
        for want in SAYS[which, machine].split("\n"):
            check("%s on the %s says: %s" % (which, machine, want[:110]), want in text, text)
        check("three series do not call themselves unfinished", "Not finished" not in text)
        code, text = said(which, made[which, machine][:2])
        check("two series say that they are two", code == 0 and "Not finished: 2 of 3 series." in text, text)

    def changed(change, key=("agents", "workstation")):
        bad = os.path.join(top, "bad")
        shutil.rmtree(bad, ignore_errors=True)
        d = [shutil.copytree(x, os.path.join(bad, os.path.basename(x))) for x in made[key]]
        change(d)
        return said(key[0], d)

    def unit(d, uid="qwen3-14b-agents-450w"):
        return os.path.join(d, "units", uid)

    def js(path, change):
        was = ag.load(path)
        change(was)
        write(path, was)

    def record(d, change, name="manifest.json"):
        """A record changed, and the unit's sums and the series' made again."""
        js(os.path.join(unit(d), name), change)
        js(os.path.join(d, "series.json"), lambda s: s["done_sums"].update({"qwen3-14b-agents-450w": reseal(unit(d))}))

    def refused(what, change, reason, key=("agents", "workstation")):
        code, text = changed(change, key)
        check("the recomputation refuses " + what, code == 1 and reason in text, text)

    def edited(d):
        p = os.path.join(unit(d), "calls.jsonl")
        text = open(p, encoding="utf-8").read()
        write(p, text.replace('"s": 6.32', '"s": 9.32', 2))

    def dated(d, day):
        for u in ag.load(d, "series.json")["done_sums"]:
            js(os.path.join(d, "units", u, "manifest.json"), lambda m: m.update(started=day + "T17:00:00Z"))
            sums = reseal(os.path.join(d, "units", u))
            js(os.path.join(d, "series.json"), lambda s, u=u, sums=sums: s["done_sums"].update({u: sums}))
    refused("two calls' time changed after their unit was hashed", lambda d: edited(d[0]), "calls.jsonl is not the file its SHA256SUMS hashes")
    refused("two calls' time changed and hashed again", lambda d: (edited(d[0]), record(d[0], lambda m: None)), "its levels do not follow from its call records")
    refused("a unit whose sums are not the series'", lambda d: (js(os.path.join(unit(d[1]), "manifest.json"), lambda m: m.update(note=1)), reseal(unit(d[1]))),
            "its sums are not the ones the series recorded")
    refused("a unit that is not done", lambda d: os.remove(os.path.join(unit(d[2]), "done")), "it is not done")
    refused("a series short of a unit", lambda d: shutil.rmtree(unit(d[2])), "it is not here")
    refused("a card that was not the unit's alone", lambda d: record(d[1], lambda m: m.update(card_alone="FAIL  another user")), "with the card its own")
    refused("a unit that failed", lambda d: record(d[1], lambda m: m.update(failed="a reason")), "does not say it was measured whole")
    refused("levels held for another time", lambda d: record(d[1], lambda c: c.update(min_seconds=30.0), "capacity.json"), "did not hold the rule's levels for the rule's time")
    refused("another plan", lambda d: js(os.path.join(d[0], "series.json"), lambda s: s.update(plan_sha256="0" * 64)), "it did not run from this repository's plan of its name")
    refused("other requests in one unit", lambda d: record(d[2], lambda m: m.update(requests_sha256="b" * 64)), "did not all ask the same requests")
    refused("two series that began on one day", lambda d: dated(d[1], "2027-01-02"), "two began on one day")
    refused("a later series named first", lambda d: d.reverse(), "not named in the order they ran")
    refused("one series named twice", lambda d: d.__setitem__(2, d[1]), "not of one machine's plans in the rule, each once")
    refused("the two machines in one table", lambda d: d.__setitem__(2, made["agents", "mac"][2]), "not of one machine's plans in the rule, each once")
    refused("the hour's series as the other question's", lambda d: d.__setitem__(slice(0, 3), made["hour", "workstation"]), "not of one machine's plans in the rule, each once")

    def lame(d):
        """One call of the hour failed; the pace is as it was."""
        u = unit(d[0], "gpt-oss-20b-hour-450w")
        rows = [json.loads(x) for x in open(os.path.join(u, "calls.jsonl"), encoding="utf-8")]
        call = next(r for r in rows if r.get("start_unix") == 1900.0)
        call.update(ok=False, prompt=None, completion=None, error="HTTPError")
        write(os.path.join(u, "calls.jsonl"), "".join(json.dumps(r) + "\n" for r in rows))
        level = next(r for r in rows if r["type"] == "level")
        js(os.path.join(u, "capacity.json"), lambda c: c.update(levels=[ag.rc.aggregate(8, level["wall_s"], [r for r in rows if r["type"] == "call"])]))
        js(os.path.join(d[0], "series.json"), lambda s: s["done_sums"].update({"gpt-oss-20b-hour-450w": reseal(u)}))
    code, text = changed(lame, ("hour", "workstation"))
    check("an hour with one failed call is not kept", code == 0 and "| gpt-oss-20b | no |" in text and "1 of 591 |" in text, text)


with tempfile.TemporaryDirectory(prefix="agents-") as work:
    main(work)
sys.exit(failed)
