#!/usr/bin/env python3
"""agents.py - how many agents one machine holds within a limit on the wait for
one step, and whether a card keeps its pace for an hour (ADR 12), from the
record of every call, by the rule in workstation/agents.json.

    agents.py table agents|hour SERIES...
                        the published text of one of the two, from the series
                        of one machine, in the order they ran

FLAGSHIP names the unpacked release. The records, what makes a unit whole, the
aggregates and the percentile are line 1's (scripts/recompute.py, which takes
the percentile from the release's own capacity.py). Here is what is read from
them: the largest number of agents at which every series kept the limit, and
the calls answered in the last ten minutes of an hour against the first ten.
"""
import contextlib
import hashlib
import json
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import recompute as rc  # noqa: E402


def load(*path):
    with open(os.path.join(*path), encoding="utf-8") as f:
        return json.load(f)


def sha256(*path):
    with open(os.path.join(*path), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


RULE = load(ROOT, "workstation", "agents.json")
PLANS = {"workstation": os.path.join(ROOT, "workstation", "plans"), "mac": os.path.join(ROOT, "mac", "plans")}
ON = {"workstation": "Measured on a workstation with an RTX 4090", "mac": "Measured on a MacBook Pro with an M4 Pro"}


def machine_of(which, names):
    """The machine whose plans the series named are, each once, or None."""
    return next((m for m, has in RULE[which]["machines"].items()
                 if names and set(names) <= set(has["plans"]) and len(set(names)) == len(names)), None)


def levels_of(udir):
    return rc.levels_from(os.path.join(udir, "calls.jsonl"))


def unit_wrong(which, machine, udir):
    """Every way a unit is not whole, or not of the rule."""
    if not os.path.isfile(os.path.join(udir, "done")):
        return ["it is not done"]
    why = rc.whole(udir)
    if why:
        return [why]
    with open(os.devnull, "w", encoding="utf-8") as quiet, contextlib.redirect_stdout(quiet):
        follows = rc.check(os.path.join(udir, "capacity.json"), os.path.join(udir, "calls.jsonl")) == 0
    if not follows:
        return ["its levels do not follow from its call records"]
    asked, m, wrong = RULE[which], load(udir, "manifest.json"), []
    if m.get("failed") or (machine == "workstation" and not str(m.get("card_alone", "")).startswith("PASS")):
        wrong.append("its manifest does not say it was measured whole, with the card its own")
    if [c for c, _, _ in levels_of(udir)] != (asked["machines"][machine].get("levels") or [asked["level"]]) \
            or load(udir, "capacity.json")["min_seconds"] != asked["min_seconds"]:
        wrong.append("it did not hold the rule's levels for the rule's time")
    return wrong


def series_wrong(which, machine, sdir):
    """Every way a series is not one of the rule."""
    s, plan = load(sdir, "series.json"), os.path.join(PLANS[machine], os.path.basename(os.path.normpath(sdir)) + ".json")
    if sha256(plan) != s["plan_sha256"]:
        return ["it did not run from this repository's plan of its name"]
    wrong = []
    for uid in (u["id"] for u in load(plan)["units"]):
        udir = os.path.join(sdir, "units", uid)
        found = unit_wrong(which, machine, udir) if os.path.isdir(udir) else ["it is not here"]
        if not found and sha256(udir, "SHA256SUMS") != s.get("done_sums", {}).get(uid):
            found = ["its sums are not the ones the series recorded"]
        wrong += ["%s: %s" % (uid, w) for w in found]
    return wrong


def held(levels, limit):
    """(the most agents held, the next number tried), either None: a number is
    held when every series kept the limit there with no failed call, and so
    did every smaller number tried. levels: [(agents, [(p95 in seconds, failed
    calls) of each series])], the fewest agents first."""
    most = None
    for c, runs in levels:
        if any(p95 is None or p95 > limit or failed for p95, failed in runs):
            return most, c
        most = c
    return most, None


def pace(calls, wall, part):
    """The calls answered in the first PART seconds of a level and in the last
    PART of its WALL. It starts with its first call. What the workers were
    still waiting for when the time was over is in neither."""
    start = min(d["start_unix"] for d in calls)
    ends = [d["start_unix"] + d["s"] - start for d in calls if d["ok"]]
    return sum(e <= part for e in ends), sum(wall - part < e <= wall for e in ends)


def spread(xs, fmt):
    if not xs:
        return "none"
    return (fmt + " (" + fmt + "-" + fmt + ")") % (statistics.median(xs), min(xs), max(xs)) if len(xs) > 1 else fmt % xs[0]


def agents(units):
    """The lines of the first question. units: {model: [unit directory of each series]}."""
    limit, prompts = RULE["agents"]["p95_limit_s"], []
    out = ["| Model | Agents held | Not held at | p95 at the number held | Calls a minute there | p95 at the next number | Failed calls |",
           "|---|---|---|---|---|---|---|"]
    ladder = []
    for model, dirs in units.items():
        runs = [[(c, rc.pct([d["s"] for d in done if d["ok"]], 0.95), rc.aggregate(c, wall, done)) for c, wall, done in levels_of(d)] for d in dirs]
        levels = [(at[0][0], [(p95, a["failed"]) for _, p95, a in at]) for at in zip(*runs)]
        most, over = held(levels, limit)
        p95 = {c: spread([p for p, _ in ps if p is not None], "%.2f s") for c, ps in levels}
        counted = [a for run in runs for _, _, a in run]
        out.append("| %s | %s | %s | %s | %s | %s | %d of %d |" % (
            model, "fewer than %d" % over if most is None else "%d" % most if over else "%d or more" % most, over or "not reached",
            p95.get(most, "none"), spread([a["calls_per_min"] for a in counted if a["concurrency"] == most], "%.1f"), p95.get(over, "none"),
            sum(a["failed"] for a in counted), sum(a["calls"] for a in counted)))
        if not ladder:
            ladder = ["", "| p95 for one step, by the number of agents | %s |" % " | ".join(map(str, p95)), "|---" * (len(p95) + 1) + "|"]
        ladder.append("| %s | %s |" % (model, " | ".join(p95.values())))
        prompts += [a["prompt_tokens_mean"] for a in counted if a["prompt_tokens_mean"]]
    return out + ladder + ["", "The limit is %g seconds. A step here read %.0f to %.0f tokens on average. An agent asks its next step the moment it has the answer to the last, "
                           "and the server works on %d steps at a time, of %d tokens at most." % (limit, min(prompts), max(prompts), RULE["slots"], RULE["tokens_a_slot"])]


def hour(units):
    """The lines of the second."""
    asked = RULE["hour"]
    minutes = asked["compared_seconds"] / 60
    out = ["| Model | Kept its pace | Calls a minute, first %.0f minutes | Last %.0f minutes | Last against first | Failed calls |" % (minutes, minutes),
           "|---|---|---|---|---|---|"]
    for model, dirs in units.items():
        done = [levels_of(d)[0][2] for d in dirs]
        both = [pace(calls, asked["min_seconds"], asked["compared_seconds"]) for calls in done]
        share, failed = [b / a if a else 0 for a, b in both], sum(not d["ok"] for calls in done for d in calls)
        out.append("| %s | %s | %s | %s | %s | %d of %d |" % (
            model, "yes" if not failed and min(share) >= asked["least_share"] else "no", spread([a / minutes for a, _ in both], "%.1f"),
            spread([b / minutes for _, b in both], "%.1f"), spread([100 * x for x in share], "%.1f%%"), failed, sum(map(len, done))))
    return out


def table(which, dirs):
    names = [os.path.basename(os.path.normpath(d)) for d in dirs]
    machine, units = machine_of(which, names), {}
    if machine is None:
        print("FAIL  the series are not of one machine's plans in the rule, each once", file=sys.stderr)
        return 1
    wrong = ["%s: %s" % (n, w) for d, n in zip(dirs, names) for w in series_wrong(which, machine, d)]
    if not wrong:
        units = {u["model"]: [os.path.join(d, "units", u["id"]) for d in dirs] for u in load(PLANS[machine], names[0] + ".json")["units"]}
        began = [load(first, "manifest.json")["started"] for first in next(iter(units.values()))]
        if began != sorted(began) or len({t[:10] for t in began}) != len(began):
            wrong.append("the series are not named in the order they ran, or two began on one day")
        if len({load(u, "manifest.json")["requests_sha256"] for us in units.values() for u in us}) != 1:
            wrong.append("the series did not all ask the same requests")
    if wrong:
        print("\n".join("FAIL  " + w for w in wrong), file=sys.stderr)
        return 1
    asked = RULE[which]
    said = {"agents": "A number of agents is held when p95 for one step is within the limit in every series, with no failed call, there and at every smaller number tried.",
            "hour": "%d agents for an hour. A model kept its pace when the last %d minutes answered at least %d%% as many calls as the first %d in every series, with no failed call." % (
                RULE["hour"]["level"], RULE["hour"]["compared_seconds"] // 60, round(100 * RULE["hour"]["least_share"]), RULE["hour"]["compared_seconds"] // 60)}[which]
    print("%s, series %s, each unit whole and recomputed from its call records, by the rule of [ADR 12](../../docs/decisions/0012-how-many-agents-one-machine-holds.md), which was "
          "committed before the first of them. %s Each level was held for %d seconds. Figures are the median of the series with the lowest and highest in brackets.\n"
          % (ON[machine], ", ".join(names), said, asked["min_seconds"]))
    if len(dirs) < RULE["series"]:
        print("Not finished: %d of %d series.\n" % (len(dirs), RULE["series"]))
    print("\n".join({"agents": agents, "hour": hour}[which](units)))
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "table" and sys.argv[2] in ("agents", "hour"):
        sys.exit(table(sys.argv[2], sys.argv[3:]))
    sys.exit(__doc__)
