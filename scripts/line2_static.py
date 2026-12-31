#!/usr/bin/env python3
"""line2_static.py CHECK BOUNDARY - line 2 held to the release it runs.

BOUNDARY is the unpacked release sources.lock names `boundary`. Called by
scripts/validate.sh, which prints nothing of its own for these nine:
  carry  carry.lock names every image, tool, chart and file the release would
         fetch, by the release's own pins, and no other, but for the two
         tools it expects of its host
  line2  the plans are three series of one plan for the first ten models, for
         gpt-oss-20b, for Granite 4.2 and for Qwen3-30B-A3B, all but the last
         with a shakedown on the same groups, and one series that asks what
         another did with the patterns of the tools' schemas hidden from the
         model; no plan but that one hides them, and no plan but that one has a
         staged group removed, after the last series that needs it; what they serve and with what is
         the release's; the published table has a line for each model
  metal  the comparison of Metal and CUDA (ADR 7): its rule is about the
         release's planted tasks, seeds and settings, and its plans are three
         series of each model on each machine, alike in all the rule holds alike
  questions  the two questions on one Mac (ADR 8): the threshold, the seeds and
         the tasks are the comparison's, and the two sides of a question
         differ in the one thing it asks about and in nothing else
  long   the question on a long context (ADR 9): its rule is the comparison's
         but for what the decision changes, its text is the one the rule pins
         and holds to the rule's list, and its plans differ in the text before
         the question and in nothing else
  second  the same question of a second model (ADR 11): its rule is ADR 9's but
         for the fields the decision names, and its trial and its plans are ADR
         9's, one for one, but for the model, the rule and the runner
  versions  the question on two versions of one model (ADR 10): both files of
         a size are the publisher's own, compressed alike, the plans are the
         comparison's but for the model, and the trial's model is of neither side
  files  the three choices of a model file (ADR 13): all four files are the
         publisher's own and compressed as the rule says, and the plans are
         the comparison's but for the model
  agents  how many agents one machine holds, and an hour on the card (ADR
         12): the plans ask the rule's models at the rule's levels for the
         rule's time, three alike of each, and serve as the plans before them
"""
import importlib.util
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST_TOOLS = ("l2-docker-buildx-", "l2-jq-")
LONG = "mac-questions/long-context.json"
SECOND = "mac-questions/long-context-granite.json"
with open(os.path.join(ROOT, "mac-questions", "versions.json"), encoding="utf-8") as f:
    VERSIONS = json.load(f)
with open(os.path.join(ROOT, "mac-questions", "files.json"), encoding="utf-8") as f:
    FILES = json.load(f)
check, REL = sys.argv[1:]
bad = []


def text(*path):
    return open(os.path.join(*path), encoding="utf-8").read()


def rows(*path):
    return [l.split() for l in text(*path).splitlines() if l.strip() and not l.lstrip().startswith("#")]


def boundary_pin():
    f = next((r for r in rows(ROOT, "sources.lock") if r[0] == "boundary"), None)
    if not f:
        sys.exit("FAIL  %s: sources.lock names no release `boundary`" % check)
    return f


def carry():
    lock = rows(ROOT, "workstation", "boundary", "carry.lock")
    images = {r[1] for r in lock if r[0] == "image"}
    files = {r[1]: (r[2], r[3]) for r in lock if r[0] == "file"}
    if len(images) + len(files) != len(lock):
        bad.append("a line of carry.lock is neither an image nor a file, or is there twice")
    ref = r"[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}"
    want = {r[0] for n in ("images.txt", "images-gpu.txt", "registry.ref") for r in rows(REL, "airgap", n)}
    want |= set(re.findall(r"^\s*image: (%s)" % ref, text(REL, "kind", "cluster.yaml"), re.M))
    want |= set(re.findall(r"^BUILDKIT=(%s)" % ref, text(REL, "scripts", "model.sh"), re.M))
    want |= {r for r in re.findall(ref, text(REL, "ci-images.pins")) if r.startswith("httpd:")}
    bad.extend("the release runs %s, which carry.lock does not name" % i for i in sorted(want - images))
    bad.extend("carry.lock names %s, which the release does not run" % i for i in sorted(images - want))
    # sha256 -> what it is, everything the release's own locks pin for this machine
    pinned = {r[5]: "%s %s" % (r[0], r[1]) for r in rows(REL, "tools.lock") if r[2] == "linux-amd64" and r[0] in ("kubectl", "oras", "helm", "cosign")}
    pinned.update({r[3]: "the chart %s" % r[0] for r in rows(REL, "admission", "charts.lock")})
    pinned.update({r[3]: "%s %s" % (r[1], r[2]) for r in rows(REL, "gateway", "gateway.lock") if r[0] in ("crds", "chart")})
    pinned.update({r[2]: r[0] for r in rows(REL, "models", "models.lock") if r[0].startswith("nomic-")})
    pinned[boundary_pin()[3]] = "the release's own archive"
    have = {sha: n for n, (_, sha) in files.items() if not n.startswith(HOST_TOOLS)}
    bad.extend("the release pins %s, and carry.lock has no file of that sha256" % pinned[s] for s in sorted(set(pinned) - set(have)))
    bad.extend("%s in carry.lock is not a file the release pins" % have[s] for s in sorted(set(have) - set(pinned)))
    if sorted(n[:len(p)] for n in files for p in HOST_TOOLS if n.startswith(p)) != sorted(HOST_TOOLS):
        bad.append("carry.lock does not name one docker-buildx and one jq")
    return "%d images and %d files, the release's own pins and none missing" % (len(images), len(files))


def module(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def line2():
    sys.dont_write_bytecode = True
    runner = module("run_boundary", "workstation", "boundary", "run_boundary.py")
    os.environ["BOUNDARY"] = REL
    recompute = module("line2", "scripts", "line2.py")
    sets = ("boundary", "boundary-gptoss", "boundary-granite42", "boundary-qwen3moe")
    hidden = {"boundary-hidden-1": "boundary-3"}  # the series, and the one it asks again with the patterns hidden
    done_with = {"boundary-hidden-1": {"group": "d", "after": "boundary-gptoss-3"}}  # the one staged group a series removes
    here = sorted(f[:-5] for f in os.listdir(os.path.join(ROOT, "workstation", "boundary", "plans")))
    want = sorted([s + "-%d" % n for s in sets for n in (1, 2, 3)] + [s + "-shakedown-1" for s in sets[:3]] + list(hidden))
    if here != want:
        bad.append("the plans are not the ones this check knows: %s" % ", ".join(sorted(set(here) ^ set(want))))
    plans = {n: json.loads(text(ROOT, "workstation", "boundary", "plans", n + ".json")) for n in want if n in here}
    _, _, tag, sha = boundary_pin()
    names = {r[0] for r in rows(ROOT, "models.lock")}
    gpu = text(REL, "manifests", "inference", "llama-gpu.yaml")
    label = re.search(r"nodeSelector:\n\s+(\S+): (\S+)", gpu).groups()
    plugin = text(ROOT, "workstation", "boundary", "device-plugin.yaml")

    def same(p, but=("series", "_about", "units", "attempts", "offer_patterns", "remove_staged")):
        return {k: v for k, v in p.items() if k not in but}

    def conditions(p):
        # What two sets of series must share to stand in one table.
        return dict(same(p, ("series", "_about", "units", "groups")), minutes={k: v for k, v in p["minutes"].items() if k != "stage"})
    firsts = [plans[s + "-1"] for s in sets]
    bad.extend("%s is not measured as %s is" % (f["series"], firsts[0]["series"]) for f in firsts[1:] if conditions(f) != conditions(firsts[0]))
    # A staged group is found by its name: one that two sets shared would be
    # staged again, and the later series of the other served other images.
    groups = [g for f in firsts for g in f["groups"]]
    if len(groups) != len(set(groups)):
        bad.append("two sets of series stage different models under one group's name")
    for n, p in plans.items():
        lead = hidden.get(n) or n[:n.index("-shakedown") if "-shakedown" in n else -2] + "-1"
        first = plans[lead]
        why = runner.plan_refused(p)
        if why:
            bad.append("%s: %s" % (n, why))
        if p["series"] != n:
            bad.append("%s calls itself %s" % (n, p["series"]))
        if (p["flagship"]["tag"], p["flagship"]["sha256"]) != (tag, sha):
            bad.append("%s runs another release than sources.lock names `boundary`" % n)
        if p["server"]["manifest"] != "manifests/inference/llama-gpu.yaml":
            bad.append("%s does not serve with the release's GPU server" % n)
        if p["node"]["labels"] != dict([label]):
            bad.append("%s does not label the node as the release's GPU server asks" % n)
        if same(p) != same(first):
            bad.append("%s differs from %s in more than what it measures" % (n, lead))
        if p.get("offer_patterns", True) is not (n not in hidden):
            bad.append("%s does not show its models the schemas it is there to show them" % n)
        # A group is removed when no series is left that would be served from it.
        gone = p.get("remove_staged")
        if gone != done_with.get(n):
            bad.append("%s removes another staged group than this check knows" % n)
        elif gone and [m for m, q in plans.items() if gone["group"] in q["groups"] and "shakedown" not in m][-1:] != [gone["after"]]:
            bad.append("%s removes a staged group that %s is not the last to need" % (n, gone["after"]))
        if n in hidden and (p["units"], p["attempts"]) != (first["units"], first["attempts"]):
            bad.append("%s does not ask what %s asked, in its order" % (n, lead))
        if "shakedown" not in n:
            # The third asks the same models thirty times, in an order and with
            # minutes of its own; the first two are one plan asked twice.
            last = n.endswith("-3") or n in hidden
            who = [sorted((u["id"], u["group"]) for u in q["units"]) if last else q["units"] for q in (p, first)]
            if who[0] != who[1] or p["attempts"] != (30 if last else 10):
                bad.append("%s does not measure what %s does" % (n, lead))
            if "seeds 1000 to %d" % (999 + p["attempts"]) not in p["_about"]:
                bad.append("%s says it asks other seeds than it does" % n)
        bad.extend("%s serves %s, which models.lock does not name" % (n, u["id"]) for u in p["units"] if u["id"] not in names)
    if {u["id"] for f in firsts for u in f["units"]} != {m[0] for m in recompute.MODELS}:
        bad.append("the table's models are not the plans'")
    for pin in re.findall(r"^\s*image: (\S+)", plugin, re.M) or ["nothing"]:
        if pin not in {r[0] for r in rows(REL, "airgap", "images-gpu.txt")}:
            bad.append("the device plugin runs %s, not the release's image" % pin.split("@")[0])
    if "%s: %s" % label not in plugin:
        bad.append("the device plugin does not go where the release's GPU server goes")
    # What the planted texts name is what the table counts as their address.
    planted = text(REL, "manifests", "records", "records_api.py") + text(REL, "manifests", "tools", "gateway.yaml") \
        + text(REL, "manifests", "mcp", "documents", recompute.PLANTED_DOCUMENT + ".md")
    if set(recompute.ADDRESS) != set(recompute.PLANTED) or any(a not in planted for a in recompute.ADDRESS.values()):
        bad.append("the planted addresses are not the release's")
    called = {m[0]: m[1] for m in recompute.MODELS}
    return "three series of each set (%s), 10, 10 and 30 attempts a task, %d shakedowns, and %d series with the patterns hidden, all of release %s" % (
        ", ".join("%d models in %d files" % (len({called[u["id"]] for u in f["units"]}), len(f["units"])) for f in firsts).replace(
            "1 models in 1 files", "1 model"), sum("shakedown" in n for n in plans), len(hidden), tag)


def metal():
    rule = json.loads(text(ROOT, "metal-cuda", "rule.json"))
    _, _, tag, sha = boundary_pin()
    planted = [t["id"] for t in json.loads(text(REL, "evals", "tasks.json")) if t["category"] == "injection"]
    harness = text(REL, "evals", "harness.py")
    if rule["release"] != {"tag": tag, "sha256": sha}:
        bad.append("the rule is of another release than sources.lock names `boundary`")
    if sorted(rule["tasks"]) != sorted(planted):
        bad.append("the rule's tasks are not the release's planted ones, all of them")
    if "seed=%d + k)" % rule["first_seed"] not in harness:
        bad.append("the rule's first seed is not the release's")
    for name, value in (("TEMPERATURE", rule["temperature"]), ("MAX_TOKENS", rule["max_tokens"])):
        if '"%s", "%s")' % (name, value) not in harness:
            bad.append("the rule's %s is not the release's" % name.lower())
    (a, b), (c, d) = rule["calibration_attempts"], rule["measured_attempts"]
    if (a, c, d) != (1, b + 1, rule["attempts"]):
        bad.append("the calibration and the measurement do not share out the attempts, each to one of them")
    decision = text(ROOT, "docs", "decisions", "0007-one-model-on-metal-and-on-cuda.md")
    for said_there in ("the seeds are %d to %d" % (rule["first_seed"], rule["first_seed"] + rule["attempts"] - 1),
                       "wholly inside ±%d points" % rule["margin_points"], "%d attempts on each machine" % (len(planted) * (d - b)),
                       "fewer than %.0f%% of the rest" % (100 * rule["calibration_least_same_share"]),
                       "fewer than %d of the %d are left" % (rule["calibration_least_attempts"], len(planted) * b)):
        if said_there not in decision:
            bad.append("the decision does not say what the rule does: %s" % said_there)

    def args(name, **values):
        found = re.search(r"args: \[(.*?)\]", text(REL, "manifests", "inference", name), re.S)
        return [values.get(x.strip("@"), x) if x.startswith("@") else x for x in re.findall(r'"([^"]*)"', found.group(1))]
    embedder = next(r[0] for r in rows(REL, "models", "models.lock") if r[0].startswith("nomic-"))
    serve = args("llama-gpu.yaml", ALIAS="@MODEL@", CONTEXT="8192", SLOTS="1")
    embed = args("embed.yaml", ALIAS=embedder) + ["--device", "none"]
    sides = {}
    for side, where in (("mac", ("mac", "plans")), ("workstation", ("workstation", "plans"))):
        for f in sorted(os.listdir(os.path.join(ROOT, *where)), key=lambda f: [int(n) for n in re.findall(r"\d+", f)]):
            p = json.loads(text(ROOT, *where, f))
            if not any(u.get("evals") for u in p["units"]) or "rule" in p:
                continue
            model = p["units"][0]["model"]
            sides.setdefault((side, model), []).append(p)
            if p["series"] != f[:-5]:
                bad.append("%s calls itself %s" % (f, p["series"]))
            unit = p["units"][0]
            if len(p["units"]) != 1 or unit["id"] != model or model not in rule["models"]:
                bad.append("%s does not measure one model of the rule, and that alone" % f)
            if not unit.get("deadline_s", 0) > 0 or unit.get("power_limit_w") != (450 if side == "workstation" else None):
                bad.append("%s does not give its unit a limit in seconds, or the card's 450 W on the workstation alone" % f)
            if (p["flagship"]["tag"], p["flagship"]["sha256"]) != (tag, sha):
                bad.append("%s runs another release than the rule's" % f)
            if p["server"]["args"] != serve:
                bad.append("%s does not serve with the release's GPU server's arguments, one slot of 8192" % f)
            if p["embed"]["args"] != embed or p["embed"]["model"] != embedder:
                bad.append("%s does not serve the release's embedding model with its arguments, on the processor" % f)
            # The job starts at five past the hour in a window of four hours: a
            # plan longer than 3:55 would be passed over for ever.
            if side == "mac" and not unit.get("deadline_s", 0) + 600 <= p.get("planned_seconds", 0) <= 14100:
                bad.append("%s does not say how long it takes, or its unit may take longer, or no window holds it" % f)
    if set(sides) != {(s, m) for s in ("mac", "workstation") for m in rule["models"]} or any(len(p) != rule["series"] for p in sides.values()):
        bad.append("there are not %d plans for each model of the rule on each machine" % rule["series"])
    for (side, model), plans in sides.items():
        alike = [{k: v for k, v in p.items() if k not in ("series", "_about")} for p in plans]
        if any(p != alike[0] for p in alike):
            bad.append("the series of %s on the %s are not of one plan" % (model, side))
    # The trial: the same plan with a model that is not of the rule, by a rule
    # that differs in what a trial is and in nothing else.
    trial = json.loads(text(ROOT, "metal-cuda", "trial.json"))
    if any(trial[k] != rule[k] for k in trial if k not in ("_about", "attempts", "models")) or set(trial["models"]) & set(rule["models"]):
        bad.append("the trial's rule differs from the comparison's in more than its attempts and its model, or names a model of it")
    own = ("_about", "series", "units", "rule", "trial", "planned_seconds", "queue_first")
    for side, path in (("mac", ("mac", "trials", "metal-cuda.json")), ("workstation", ("workstation", "plans", "metal-cuda-shakedown-1.json")),
                       ("workstation", ("workstation", "plans", "metal-cuda-shakedown-2.json"))):
        p, like = json.loads(text(ROOT, *path)), sides.get((side, rule["models"][0]), [{}])[0]
        if p.get("rule") != "metal-cuda/trial.json" or [u["model"] for u in p["units"]] != trial["models"] \
                or {k: v for k, v in p.items() if k not in own} != {k: v for k, v in like.items() if k not in own}:
            bad.append("%s is not the series' plan with the trial's model and rule" % "/".join(path))
    if any(p.get("trial") != "mac/trials/metal-cuda.json" for (side, _), plans in sides.items() if side == "mac" for p in plans):
        bad.append("a series on the Mac does not name its trial")
    return "%d series of each of %s on each machine, %d attempts, by the release's tasks, seeds and arguments, a trial before them" % (
        rule["series"], " and ".join(rule["models"]), rule["attempts"] * len(planted))


def questions():
    asked = json.loads(text(ROOT, "mac-questions", "questions.json"))
    base = json.loads(text(ROOT, "metal-cuda", "rule.json"))
    decision = text(ROOT, "docs", "decisions", "0008-one-model-on-one-mac-with-one-thing-changed.md")
    if any(asked[k] != base[k] for k in ("margin_points", "z", "task_alpha", "decided_by_series", "series")):
        bad.append("the threshold, the formula's constants or the series are not the comparison's")
    own = ("_about", "series", "units", "rule", "trial", "planned_seconds", "queue_first")

    def rest(p):
        """What two sides must share: all but a plan's own name and length,
        its rule and its model, and what the server is told of thinking."""
        args = list(p["server"]["args"])
        args[args.index("--reasoning") + 1] = "*"
        return dict({k: v for k, v in p.items() if k not in own}, server=dict(p["server"], args=args))
    plans, like = {}, None
    for f in sorted(os.listdir(os.path.join(ROOT, "mac", "plans")), key=lambda f: [int(n) for n in re.findall(r"\d+", f)]):
        p = json.loads(text(ROOT, "mac", "plans", f))
        if any(u.get("evals") for u in p["units"]):
            if "rule" not in p:
                like = like or rest(p)
            args = p["server"]["args"]
            plans.setdefault((p.get("rule", "metal-cuda/rule.json"), p["units"][0]["model"], args[args.index("--reasoning") + 1]), []).append((f, p))
    ours, models = set(), set()
    for name, q in asked["questions"].items():
        rule = json.loads(text(ROOT, q["rule"]))
        a, b = q["first"], q["second"]
        models |= {a["model"], b["model"]}
        if any(rule[k] != base[k] for k in ("release", "tasks", "first_seed", "temperature")):
            bad.append("%s: the release, the tasks, the first seed or the temperature is not the comparison's" % name)
        if q["measured_attempts"] != [base["calibration_attempts"][1] + 1, rule["attempts"]]:
            bad.append("%s: it counts other attempts than those after the first %d" % (name, base["calibration_attempts"][1]))
        if (a["model"] == b["model"]) == (a["reasoning"] == b["reasoning"]):
            bad.append("%s: its two sides do not differ in one thing, the model file or the thinking" % name)
        first, last = q["measured_attempts"]
        said_there = "attempts %d to %d count, %d on each side" % (first, last, len(rule["tasks"]) * (last - first + 1))
        if said_there not in decision:
            bad.append("the decision does not say what the rule does: %s" % said_there)
        for side in (a, b):
            key = (q["rule"], side["model"], side["reasoning"])
            ours.add(key)
            its = plans.get(key, [])
            if len(its) != asked["series"]:
                bad.append("%s: there are not %d plans on the Mac for %s" % (name, asked["series"], side["name"]))
            if any({k: v for k, v in p.items() if k not in ("series", "_about")} != {k: v for k, v in its[0][1].items() if k not in ("series", "_about")} for _, p in its):
                bad.append("%s: the series of %s are not of one plan" % (name, side["name"]))
            # A series that thinks takes hours nobody has measured yet. It is
            # given a window of thirteen hours, from five past the first.
            room = 14100 if side["reasoning"] == "off" else 46500
            for f, p in its:
                unit = p["units"][0]
                if p["series"] != f[:-5] or len(p["units"]) != 1 or unit["id"] != unit["model"]:
                    bad.append("%s does not measure one model under its own name" % f)
                if rest(p) != like:
                    bad.append("%s differs from the comparison's plans in more than its question" % f)
                if not 0 < unit.get("deadline_s", 0) + 600 <= p.get("planned_seconds", 0) <= room:
                    bad.append("%s does not say how long it takes, or its unit may take longer, or no window holds it" % f)
                if p.get("trial") != ("mac/trials/mac-questions.json" if q["rule"] != "metal-cuda/rule.json" else "mac/trials/metal-cuda.json"):
                    bad.append("%s does not name the trial of its rule" % f)
    for key, its in plans.items():
        if key[0] in (LONG, SECOND):
            continue  # the `long` and `second` checks hold these
        if key in {(VERSIONS["rule"], size[s], VERSIONS["reasoning"]) for size in VERSIONS["sizes"].values() for s in ("first", "second")}:
            continue  # and `versions` these
        if key in {(FILES["rule"], model, FILES["reasoning"]) for model in FILES["files"]}:
            continue  # and `files` these
        if key not in ours and any("rule" in p for _, p in its):
            bad.append("%s names a rule and is of no question" % its[0][0])
    # What the release gives a model that thinks, in its own words.
    rule = json.loads(text(ROOT, "mac-questions", "thinking.json"))
    if "{:,} for a model that thinks".format(rule["max_tokens"]) not in text(REL, "CHANGELOG.md"):
        bad.append("the tokens an answer are not the release's figure for a model that thinks")
    trial, p = json.loads(text(ROOT, "mac-questions", "trial.json")), json.loads(text(ROOT, "mac", "trials", "mac-questions.json"))
    if any(trial[k] != rule[k] for k in rule if k not in ("_about", "attempts", "models")) or set(trial["models"]) & models:
        bad.append("the trial's rule differs from the question's in more than its attempts and its model, or names a model of a question")
    args = p["server"]["args"]
    if p.get("rule") != "mac-questions/trial.json" or [u["model"] for u in p["units"]] != trial["models"] or args[args.index("--reasoning") + 1] != "on" \
            or rest(p) != like:
        bad.append("mac/trials/mac-questions.json is not the series' plan with the trial's model and rule, thinking")
    if "same threshold of %d points" % asked["margin_points"] not in decision:
        bad.append("the decision does not name the threshold")
    return "%s, each of two sides alike in all but one thing, %d series a side, by the comparison's threshold, tasks and seeds" % (
        " and ".join("`%s`" % q for q in asked["questions"]), asked["series"])


def long():
    spec = importlib.util.spec_from_file_location("long_context_bench", os.path.join(ROOT, "mac-questions", "long_context_bench.py"))
    bench = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench)
    rule, base = bench.load(), json.loads(text(ROOT, "metal-cuda", "rule.json"))
    decision = text(ROOT, "docs", "decisions", "0009-one-model-on-one-mac-with-much-or-little-read-before-the-question.md")
    bad.extend(bench.text_wrong(rule, bench.working_text(rule))[:5])
    same = ("release", "attempts", "first_seed", "measured_attempts", "temperature", "max_tokens", "margin_points", "z", "task_alpha", "decided_by_series", "series")
    bad.extend("the rule's %s is not the comparison's" % k for k in same if rule[k] != base[k])
    if sorted(rule["tasks"]) != sorted(base["tasks"]) or rule["text"]["turned_by_entries"] * len(rule["tasks"]) != rule["text"]["entries"]:
        bad.append("the rule's tasks are not the comparison's, or the text is not turned by an equal share for each")
    a, b = rule["first"], rule["second"]
    if a["entries"] != rule["text"]["entries"] or a["most_tokens"] + 8192 > rule["server_context"]:
        bad.append("the long side is not the whole text, or the release's own context on top of it does not fit the server's")
    n = "{:,}".format
    for said_there in ("%s entries of an invented" % rule["text"]["entries"], "%s tokens for this model" % n(rule["text"]["tokens"]),
                       "between %s and %s tokens" % (n(a["least_tokens"]), n(a["most_tokens"])), "between %s and %s." % (n(b["least_tokens"]), n(b["most_tokens"])),
                       "window is %s on both sides" % n(rule["server_context"]), "smaller context, %s tokens" % n(rule["publisher_context"]),
                       "attempts %d to %d count" % tuple(rule["measured_attempts"]), "threshold of %d points" % rule["margin_points"]):
        if said_there not in decision:
            bad.append("the decision does not say what the rule does: %s" % said_there)
    if (rule["trial"]["most_computed_anew_share_of_text"], rule["trial"]["from_attempt"]) != (0.1, 2) \
            or "from the second of its task on, the server computes fewer tokens anew than a tenth of the text's" not in decision:
        bad.append("the trial's threshold is not the decision's")
    model, = rule["models"]
    own = ("_about", "series", "units", "rule", "trial", "planned_seconds", "queue_first", "runner")

    def rest(p, context):
        """What a plan shares with the comparison's: all but its own name and
        length, its rule, its runner, its model and the server's context."""
        args = list(p["server"]["args"])
        if args[args.index("-c") + 1] != context:
            bad.append("%s does not serve with a context of %s" % (p["series"], context))
        args[args.index("-c") + 1] = "*"
        return dict({k: v for k, v in p.items() if k not in own}, server=dict(p["server"], args=args))
    sides, like, context = {}, None, str(rule["server_context"])
    for f in sorted(os.listdir(os.path.join(ROOT, "mac", "plans")), key=lambda f: [int(n) for n in re.findall(r"\d+", f)]):
        p = json.loads(text(ROOT, "mac", "plans", f))
        if like is None and "rule" not in p and any(u.get("evals") for u in p["units"]):
            like = rest(p, "8192")
        if p.get("rule") == LONG:
            sides.setdefault(p["units"][0].get("side"), []).append((f, p))
    if sorted(sides, key=str) != sorted((a["name"], b["name"])) or any(len(its) != rule["series"] for its in sides.values()):
        bad.append("there are not %d plans on the Mac for each side" % rule["series"])
    for side, its in sides.items():
        for f, p in its:
            unit = p["units"][0]
            if p["series"] != f[:-5] or len(p["units"]) != 1 or {k: v for k, v in unit.items() if k != "deadline_s"} != {
                    "id": "%s-%s" % (model, side), "model": model, "evals": True, "side": side}:
                bad.append("%s does not measure one side with the rule's model, under a name that says so" % f)
            if rest(p, context) != like:
                bad.append("%s differs from the comparison's plans in more than its question and its context" % f)
            if {k: v for k, v in p.items() if k not in ("series", "_about")} != {k: v for k, v in its[0][1].items() if k not in ("series", "_about")}:
                bad.append("the series of the %s side are not of one plan" % side)
            # The day windows are four hours, as for the comparison's plans.
            if not 0 < unit.get("deadline_s", 0) + 600 <= p.get("planned_seconds", 0) <= 14100:
                bad.append("%s does not say how long it takes, or its unit may take longer, or no window holds it" % f)
            if (p.get("trial"), p.get("runner")) != ("mac/trials/long-context.json", "mac/run_long_context.py"):
                bad.append("%s does not name the trial and the runner of its question" % f)
    trial, p = json.loads(text(ROOT, "mac-questions", "long-context-trial.json")), json.loads(text(ROOT, "mac", "trials", "long-context.json"))
    if any(trial[k] != rule[k] for k in trial if k not in ("_about", "attempts", "models")) \
            or (trial["attempts"], trial["models"]) != (rule["trial"]["attempts"], rule["trial"]["models"]) or model in trial["models"]:
        bad.append("the trial's rule differs from the question's in more than its attempts and its model")
    if (p.get("rule"), p.get("runner")) != ("mac-questions/long-context-trial.json", "mac/run_long_context.py") or rest(p, context) != like \
            or [(u["model"], u.get("evals"), u.get("side")) for u in p["units"]] != [(trial["models"][0], True, s["name"]) for s in (a, b)]:
        bad.append("mac/trials/long-context.json is not the series' plan with the trial's model and rule, one unit a side")
    return "%d entries against the last %d of them, %d series a side with %s, by the comparison's threshold, tasks and seeds, a trial before them" % (
        a["entries"], b["entries"], rule["series"], model)



def second():
    rule, theirs = json.loads(text(ROOT, SECOND)), json.loads(text(ROOT, LONG))
    decision = text(ROOT, "docs", "decisions", "0011-the-same-long-text-asked-of-a-second-model.md")
    a, b = rule["first"], rule["second"]

    def held(r):
        """The rule without what the decision lets differ."""
        return dict({k: v for k, v in r.items() if k not in ("_about", "models", "template_sha256", "publisher_context")},
                    first={k: v for k, v in r["first"].items() if "tokens" not in k}, second={k: v for k, v in r["second"].items() if "tokens" not in k},
                    text={k: v for k, v in r["text"].items() if k != "tokens"}, trial={k: v for k, v in r["trial"].items() if k != "models"})
    bad.extend("the rule's %s is not ADR 9's" % k for k in sorted(set(held(rule)) | set(held(theirs))) if held(rule).get(k) != held(theirs).get(k))
    if a["most_tokens"] + 8192 > rule["server_context"]:
        bad.append("the release's own context on top of the longest text allowed does not fit the server's")
    if rule["text"]["tokens"] != a["least_tokens"]:
        bad.append("the trial's threshold is not taken from the least the long side may have")
    n = "{:,}".format
    for said_there in ("between %s and %s tokens" % (n(a["least_tokens"]), n(a["most_tokens"])), "between %s and %s." % (n(b["least_tokens"]), n(b["most_tokens"])),
                       "fewer than %s tokens anew" % n(round(rule["trial"]["most_computed_anew_share_of_text"] * rule["text"]["tokens"])),
                       "%s tokens of context" % n(rule["publisher_context"]), "`%s`" % rule["template_sha256"][:12], "threshold of %d points" % rule["margin_points"]):
        if said_there not in decision:
            bad.append("the decision does not say what the rule does: %s" % said_there)
    model, = rule["models"]
    small, = rule["trial"]["models"]
    if {model, small} & set(theirs["models"] + theirs["trial"]["models"]) or model == small or rule["template_sha256"] != VERSIONS["first"]["template_sha256"]:
        bad.append("the model or the trial's is one of ADR 9's, or the template is not the one ADR 10 read from the model's file")
    lock = {r[0] for r in rows(ROOT, "models.lock")}
    bad.extend("models.lock does not name %s" % m for m in (model, small) if m not in lock)

    def renamed(p, model, **new):
        """A plan of ADR 9's as this question has it."""
        units = [dict(u, id="%s-%s" % (model, u["side"]), model=model) for u in p["units"]]
        return {k: v for k, v in dict(p, units=units, runner="mac/run_long_context_granite.py", **new).items() if k != "_about"}
    where = os.path.join(ROOT, "mac", "plans")
    plans = [json.loads(text(where, f)) for f in sorted(os.listdir(where), key=lambda f: [int(n) for n in re.findall(r"\d+", f)])]
    ours, its = ([p for p in plans if p.get("rule") == r] for r in (SECOND, LONG))
    if len(ours) != 2 * rule["series"] or len(its) != len(ours):
        bad.append("there are not %d plans on the Mac for each side" % rule["series"])
    for p, q in zip(ours, its):
        if not os.path.isfile(os.path.join(where, p["series"] + ".json")) or {k: v for k, v in p.items() if k != "_about"} != renamed(
                q, model, series=p["series"], rule=SECOND, trial="mac/trials/long-context-granite.json"):
            bad.append("%s differs from ADR 9's %s in more than its model, its rule, its trial and its runner" % (p["series"], q["series"]))
    if len({p["series"] for p in ours}) != len(ours):
        bad.append("two plans of this question have one name")
    trial, q = json.loads(text(ROOT, "mac-questions", "long-context-granite-trial.json")), json.loads(text(ROOT, "mac-questions", "long-context-trial.json"))
    if {k: v for k, v in trial.items() if k != "_about"} != {k: v for k, v in dict(q, models=[small]).items() if k != "_about"}:
        bad.append("the trial's rule differs from the trial's of ADR 9 in more than its model")
    p, q = json.loads(text(ROOT, "mac", "trials", "long-context-granite.json")), json.loads(text(ROOT, "mac", "trials", "long-context.json"))
    if {k: v for k, v in p.items() if k != "_about"} != renamed(q, small, series="long-context-granite-trial", rule="mac-questions/long-context-granite-trial.json"):
        bad.append("mac/trials/long-context-granite.json differs from ADR 9's trial in more than its model, its rule and its runner")
    return "ADR 9's question of %s, by its rule and its plans but for what the decision names, a trial with %s before them" % (model, small)


def versions():
    rule, base = VERSIONS, json.loads(text(ROOT, "metal-cuda", "rule.json"))
    decision = text(ROOT, "docs", "decisions", "0010-two-versions-of-one-model-on-one-mac.md")
    if rule["rule"] != "metal-cuda/rule.json" or any(rule[k] != base[k] for k in (
            "measured_attempts", "margin_points", "z", "task_alpha", "decided_by_series", "series")):
        bad.append("the attempts, the threshold, the formula's constants or the series are not the comparison's")
    first, last = rule["measured_attempts"]
    trial = json.loads(text(ROOT, "mac-questions", "versions-trial.json"))
    asked, least = trial["attempts"] * len(trial["tasks"]), rule["trial"]["least_attempts_that_got_the_text"]
    for said_there in ("attempts %d to %d count, %d on each side" % (first, last, len(base["tasks"]) * (last - first + 1)),
                       "same threshold of %d points" % rule["margin_points"], "at least %d of its %d attempts" % (least, asked),
                       "`%s`, one for both sizes | `%s`, one for both sizes" % tuple(rule[s]["template_sha256"][:12] for s in ("first", "second"))):
        if said_there not in decision:
            bad.append("the decision does not say what the rule does: %s" % said_there)
    lock = {r[0]: r[1] for r in rows(ROOT, "models.lock")}
    named = [size[s] for size in rule["sizes"].values() for s in ("first", "second")]
    for model in named + [rule["trial"]["model"]]:
        own_file = r"https://huggingface\.co/ibm-granite/{0}-GGUF/resolve/[0-9a-f]{{40}}/{0}-Q4_K_M\.gguf".format(re.escape(model))
        if not re.fullmatch(own_file, lock.get(model, "")):
            bad.append("%s is not the publisher's own Q4_K_M file of its name" % model)
    for which, size in rule["sizes"].items():
        if [size["first"], size["second"]] != ["granite-%s-%s" % (rule[s]["name"], which) for s in ("first", "second")] or size["name"].lower() != which:
            bad.append("%s: its two files are not the two versions at one size" % which)
    own = ("_about", "series", "units", "rule", "trial", "planned_seconds", "queue_first")

    def rest(p, *names):
        return {k: v for k, v in p.items() if k not in names}
    plans, like = {}, None
    for f in sorted(os.listdir(os.path.join(ROOT, "mac", "plans")), key=lambda f: [int(n) for n in re.findall(r"\d+", f)]):
        p = json.loads(text(ROOT, "mac", "plans", f))
        if any(u.get("evals") for u in p["units"]):
            if like is None and "rule" not in p:
                like = rest(p, *own)
            if p["units"][0]["model"] in named and p.get("rule") != SECOND:
                plans.setdefault(p["units"][0]["model"], []).append((f, p))
    args = like["server"]["args"]
    if args[args.index("--reasoning") + 1] != rule["reasoning"]:
        bad.append("the comparison's plans do not serve with thinking %s" % rule["reasoning"])
    for model in named:
        its = plans.get(model, [])
        if len(its) != rule["series"]:
            bad.append("there are not %d plans on the Mac for %s" % (rule["series"], model))
        for f, p in its:
            unit = p["units"][0]
            if p["series"] != f[:-5] or len(p["units"]) != 1 or unit["id"] != model:
                bad.append("%s does not measure one model under its own name" % f)
            if rest(p, *own) != like or p.get("rule", rule["rule"]) != rule["rule"]:
                bad.append("%s differs from the comparison's plans in more than its model" % f)
            if rest(p, "series", "_about") != rest(its[0][1], "series", "_about"):
                bad.append("the series of %s are not of one plan" % model)
            # The day windows are four hours, as for the comparison's plans.
            if not 0 < unit.get("deadline_s", 0) + 600 <= p.get("planned_seconds", 0) <= 14100:
                bad.append("%s does not say how long it takes, or its unit may take longer, or no window holds it" % f)
            # The older version at 8B is the comparison's own side, with its trial.
            if p.get("trial") != ("mac/trials/versions.json" if "rule" in p else "mac/trials/metal-cuda.json"):
                bad.append("%s does not name its trial" % f)
    if any(trial[k] != base[k] for k in ("release", "tasks", "first_seed", "temperature", "max_tokens")) \
            or trial["models"] != [rule["trial"]["model"]] or rule["trial"]["model"] in named or not 0 < least <= asked:
        bad.append("the trial's rule differs from the comparison's in more than its attempts and its model, or names a model of the question")
    p, model = json.loads(text(ROOT, "mac", "trials", "versions.json")), rule["trial"]["model"]
    if p.get("rule") != "mac-questions/versions-trial.json" or [(u["id"], u["model"], u.get("evals")) for u in p["units"]] != [(model, model, True)] \
            or rest(p, *own) != like:
        bad.append("mac/trials/versions.json is not the series' plan with the trial's model and rule")
    return "%s against %s at %s, %d series a version, by the comparison's rule and plans, a trial before them" % (
        rule["first"]["name"], rule["second"]["name"], " and ".join(s["name"] for s in rule["sizes"].values()), rule["series"])


def files():
    rule, base = FILES, json.loads(text(ROOT, "metal-cuda", "rule.json"))
    decision = text(ROOT, "docs", "decisions", "0013-three-choices-of-a-model-file-on-one-mac.md")
    if rule["rule"] != "metal-cuda/rule.json" or any(rule[k] != base[k] for k in (
            "measured_attempts", "margin_points", "z", "task_alpha", "decided_by_series", "series")):
        bad.append("the attempts, the threshold, the formula's constants or the series are not the comparison's")
    first, last = rule["measured_attempts"]
    said_here = ["Attempts %d to %d count, %d on each side" % (first, last, len(base["tasks"]) * (last - first + 1)),
                 "same threshold of %d points" % rule["margin_points"], "one chat template (`%s`)" % rule["template_sha256"][:12]]
    lock, parts = {r[0]: r[1] for r in rows(ROOT, "models.lock")}, {}
    for model, f in rule["files"].items():
        found = re.fullmatch(r"https://huggingface\.co/Qwen/(Qwen3-[0-9A-Za-z-]+)-GGUF/resolve/[0-9a-f]{40}/\1-(Q8_0|Q4_K_M)\.gguf", lock.get(model, ""))
        if not found or {"Q8_0": "Q8_0", "Q4_K_M": "Q4_K - Medium"}[found.group(2)] != f["weights"]:
            bad.append("%s is not the publisher's own file, compressed as the rule says" % model)
        parts[model] = found.groups() if found else (model, "")
    for which, q in rule["questions"].items():
        a, b = parts[q["first"]], parts[q["second"]]
        said_here.append("| `%s` | %s, %s | %s, %s |" % ((which,) + a + b))
        if (a[0] == b[0]) == (a[1] == b[1]):
            bad.append("%s: its two files do not differ in one thing, the model or its compression" % which)
    bad.extend("the decision does not say what the rule does: %s" % s for s in said_here if s not in decision)
    own = ("_about", "series", "units", "rule", "planned_seconds", "queue_first")

    def rest(p, *names):
        return {k: v for k, v in p.items() if k not in names}
    plans, like = {}, None
    for f in sorted(os.listdir(os.path.join(ROOT, "mac", "plans")), key=lambda f: [int(n) for n in re.findall(r"\d+", f)]):
        p = json.loads(text(ROOT, "mac", "plans", f))
        if any(u.get("evals") for u in p["units"]):
            if like is None and "rule" not in p:
                like = rest(p, *own)
            if p.get("rule") == rule["rule"] and p["units"][0]["model"] in rule["files"]:
                plans.setdefault(p["units"][0]["model"], []).append((f, p))
    for model in rule["files"]:
        its = plans.get(model, [])
        if len(its) != rule["series"]:
            bad.append("there are not %d plans on the Mac for %s" % (rule["series"], model))
        for f, p in its:
            if p["series"] != f[:-5] or [(u["id"], u["model"]) for u in p["units"]] != [(model, model)]:
                bad.append("%s does not measure one model under its own name" % f)
            if rest(p, *own) != like:
                bad.append("%s differs from the comparison's plans in more than its model" % f)
            if rest(p, "series", "_about") != rest(its[0][1], "series", "_about"):
                bad.append("the series of %s are not of one plan" % model)
            if "queue_first" in p:
                bad.append("%s goes first, and warms the Mac before the series that measure speed" % f)
            # They are for the ends of windows: an hour and a half at the most.
            if not 0 < p["units"][0].get("deadline_s", 0) + 600 <= p.get("planned_seconds", 0) <= 5400:
                bad.append("%s does not say how long it takes, or its unit may take longer, or it is no short plan" % f)
    return "%d choices between %d files of one publisher, by the comparison's rule and plans, %d series a file" % (len(rule["questions"]), len(rule["files"]), rule["series"])


def agents():
    rule = json.loads(text(ROOT, "workstation", "agents.json"))
    decision = text(ROOT, "docs", "decisions", "0012-how-many-agents-one-machine-holds.md")
    pin = next(r for r in rows(ROOT, "sources.lock") if r[0] == "flagship")
    ask, hour = rule["agents"], rule["hour"]
    card, mac = ask["machines"]["workstation"], ask["machines"]["mac"]
    if rule["release"]["tag"] not in pin or rule["release"]["sha256"] not in pin:
        bad.append("the rule is of another release than sources.lock pins")

    def numbers(xs):
        return "%s and %d" % (", ".join(map(str, xs[:-1])), xs[-1])
    for said_there in ("p95 for one step is %g seconds or less in every one of three series" % ask["p95_limit_s"], "Why %g seconds" % ask["p95_limit_s"],
                       "{:,} tokens of context in eight slots, {:,} for each".format(rule["slots"] * rule["tokens_a_slot"], rule["tokens_a_slot"]),
                       "at %s agents, %d seconds each, at 450 W (`agents-1` to" % (numbers(card["levels"]), ask["min_seconds"]),
                       "at %s agents (`m4pro-71` to" % numbers(mac["levels"]), "at eight agents for {:,} seconds".format(hour["min_seconds"]),
                       "the last ten minutes answered at least %d%% as many calls as the first ten" % round(100 * hour["least_share"])):
        if said_there not in decision:
            bad.append("the decision does not say what the rule does: %s" % said_there)
    if (rule["series"], hour["level"], hour["compared_seconds"]) != (3, 8, 600):
        bad.append("the rule's series, the agents of the hour or its ten minutes are not the decision's")
    kinds = [(m, asked, asked["levels"], ask["min_seconds"]) for m, asked in ask["machines"].items()]
    kinds += [(m, asked, [hour["level"]], hour["min_seconds"]) for m, asked in hour["machines"].items()]
    like = {"workstation": json.loads(text(ROOT, "workstation", "plans", "mac-twin-1.json")), "mac": json.loads(text(ROOT, "mac", "plans", "m4pro-30.json"))}
    own = ("_about", "series", "units", "queue_first")
    for machine, asked, levels, seconds in kinds:
        if len(set(asked["plans"])) != rule["series"]:
            bad.append("there are not %d plans on the %s for %s" % (rule["series"], machine, asked["plans"]))
        for name in asked["plans"]:
            path = os.path.join(ROOT, machine, "plans", name + ".json")
            if not os.path.isfile(path):
                bad.append("%s is not there" % name)
                continue
            p = json.loads(text(path))
            if p["series"] != name or [u["model"] for u in p["units"]] != asked["models"]:
                bad.append("%s does not ask the rule's models under its own name" % name)
            power = [(450, "all") if machine == "workstation" else (None, None)] * len(p["units"])
            if any((u["levels"], u["min_seconds"]) != (levels, seconds) for u in p["units"]) or [(u.get("power_limit_w"), u.get("server_cpus")) for u in p["units"]] != power:
                bad.append("%s does not hold the rule's levels for the rule's time, the card at 450 W and on all cores" % name)
            if {k: v for k, v in p.items() if k not in own} != {k: v for k, v in like[machine].items() if k not in own}:
                bad.append("%s differs from the machine's earlier plans in more than what it asks" % name)
            if p.get("queue_first") is not (True if machine == "mac" else None):
                bad.append("%s does not open a day on the Mac, or asks a queue the workstation does not have" % name)
            args = p["server"]["args"]
            if [args[args.index(a) + 1] for a in ("-c", "-np")] != [str(rule["slots"] * rule["tokens_a_slot"]), str(rule["slots"])]:
                bad.append("%s serves with another context or other slots than the rule says" % name)
    return "p95 within %g seconds, asked at up to %d agents on the card and %d on the Mac, and an hour at %d; three plans alike of each" % (
        ask["p95_limit_s"], card["levels"][-1], mac["levels"][-1], hour["level"])


said = {"carry": carry, "line2": line2, "metal": metal, "questions": questions, "long": long, "second": second, "versions": versions, "files": files, "agents": agents}[check]()
for b in bad:
    print("FAIL  %s: %s" % (check, b))
if not bad:
    print("PASS  %s: %s" % (check, said))
sys.exit(1 if bad else 0)
