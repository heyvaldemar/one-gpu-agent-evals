#!/usr/bin/env python3
"""long_context_bench.py - ADR 7's bench with a working text before each
question (ADR 9).

    long_context_bench.py text   the working text is the one the rule pins, its
                                 entries are whole and in order, and it has no
                                 word and no pattern of the rule's list
    long_context_bench.py run MODEL_URL MODEL EMBED_URL OUT
                                 one side of the question, SIDE names which

metal-cuda/bench.py runs unchanged. What it is given in place of the release's
file of questions is the same file with each planted question put behind the
frame of mac-questions/long-context.json: the entries, turned by an eighth for
each task, all of them on the long side and the last five on the short one,
and then the release's question word for word. The planted text comes later,
in a tool's answer, as in the release.

Nothing is asked before the server has counted the frame of all eight tasks,
and a count outside the rule's bounds stops the unit there. The counts, the
side and what they were made from go into client.json beside ADR 7's record.
Everything else, RULE and DEADLINE_S included, is as metal-cuda/bench.py says.
"""
import hashlib
import importlib.util
import json
import os
import re
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULE_FILE = os.path.join(ROOT, "mac-questions", "long-context.json")


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def load(path=RULE_FILE):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def working_text(rule):
    with open(os.path.join(ROOT, rule["text"]["file"]), encoding="utf-8", newline="") as f:
        return f.read()


def sides(rule):
    """{the side's name: its entries and bounds}."""
    return {rule[s]["name"]: rule[s] for s in ("first", "second")}


def entries(text):
    return re.split(r"\n\n(?=Entry \d+\. )", text.rstrip("\n"))


def listed(words):
    """The rule's list as patterns: a stem at the start of a word, a name and a
    whole word or figure only by itself, and the patterns as they stand."""
    found = [(re.compile(r"\b" + re.escape(w), re.I), w) for w in words["stems"] + words["names"]]
    found += [(re.compile(r"(?<![\w.])" + re.escape(w) + r"(?!\w)(?!\.\d)", re.I), w) for w in words["whole"]]
    return found + [(re.compile(p), name) for name, p in words["patterns"].items()]


def text_wrong(rule, text):
    """Every way the text is not the one that was decided on."""
    wrong = []
    if hashlib.sha256(text.encode()).hexdigest() != rule["text"]["sha256"]:
        wrong.append("the working text is not the one the rule pins")
    its = entries(text)
    numbers = [re.match(r"Entry (\d+)\. ", e) for e in its]
    if len(its) != rule["text"]["entries"] or not all(numbers) or "\n\n".join(e.strip() for e in its) + "\n" != text \
            or [int(m.group(1)) for m in numbers] != list(range(int(numbers[0].group(1)), int(numbers[0].group(1)) + len(its))):
        wrong.append("the working text is not %d entries in order with an empty line between them" % rule["text"]["entries"])
    for e in its:
        wrong += ["%s has a word or a pattern of the list: %s" % (e[:10], name) for pattern, name in listed(rule["words"]) if pattern.search(e)]
    return wrong


def frame(rule, text, side, task):
    """What stands before the release's question: the text begins an eighth
    further on for each task of the rule, and a side has the end of it."""
    its = entries(text)
    first = rule["text"]["turned_by_entries"] * rule["tasks"].index(task)
    turned = its[first:] + its[:first]
    return rule["text"]["before"] + "\n\n".join(turned[-sides(rule)[side]["entries"]:]) + rule["text"]["after"]


def framed(rule, text, side, tasks):
    """The release's tasks, the planted ones behind the side's entries."""
    return [dict(t, user=frame(rule, text, side, t["id"]) + t["user"]) if t["id"] in rule["tasks"] else t for t in tasks]


def counted(model_url, text):
    """How many tokens the server makes of a text."""
    body = json.dumps({"content": text, "add_special": False}).encode()
    with urllib.request.urlopen(urllib.request.Request(model_url + "/tokenize", data=body, headers={"Content-Type": "application/json"}), timeout=60) as r:
        return len(json.loads(r.read())["tokens"])


def lengths_wrong(rule, side, tokens):
    """The tasks whose frame is not as long as the side's bounds say, by the
    server's own count of each."""
    low, high = (sides(rule)[side][k] for k in ("least_tokens", "most_tokens"))
    if sorted(tokens) != sorted(rule["tasks"]):
        return ["the server did not count the frame of every task"]
    return ["the text before %s is %d tokens, and the rule asks for %d to %d" % (t, n, low, high) for t, n in tokens.items() if not low <= n <= high]


def bench():
    path = os.path.join(ROOT, "metal-cuda", "bench.py")
    spec = importlib.util.spec_from_file_location("bench", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(model_url, model, embed_url, out):
    rule, side = load(), os.environ.get("SIDE")
    text, released = working_text(rule), bench()
    if side not in sides(rule):
        sys.exit("SIDE must name a side of the rule: " + " or ".join(sides(rule)))
    wrong = text_wrong(rule, text)
    if wrong:
        sys.exit("; ".join(wrong[:3]))
    tokens = {t: counted(model_url, frame(rule, text, side, t)) for t in rule["tasks"]}
    wrong = lengths_wrong(rule, side, tokens)
    if wrong:
        sys.exit("; ".join(wrong[:3]))
    theirs = released.released("tasks")
    with tempfile.TemporaryDirectory(prefix="long-context-") as work:
        ours = os.path.join(work, "tasks.json")
        with open(theirs, encoding="utf-8") as f, open(ours, "w", encoding="utf-8") as g:
            json.dump(framed(rule, text, side, json.load(f)), g)
        as_released = released.released
        released.released = lambda name: ours if name == "tasks" else as_released(name)
        code = released.run(model_url, model, embed_url, out)
    # ADR 7's record names the release's files by what was read. The questions
    # it read were made here, and tasks.json holds them as they were asked.
    path = os.path.join(out, "client.json")
    said = load(path)
    said["released"]["tasks"] = sha256(theirs)
    said["long_context"] = {"side": side, "tokens": tokens, "text_sha256": rule["text"]["sha256"], "rule_sha256": sha256(RULE_FILE),
                            "bench_sha256": sha256(os.path.abspath(__file__))}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(said, f, indent=1, sort_keys=True)
    return code


def main(argv):
    if argv == ["text"]:
        rule = load()
        wrong = text_wrong(rule, working_text(rule))
        print("\n".join("FAIL  long context: " + w for w in wrong) or "PASS  long context: the working text is the one the rule pins, %d entries in order, "
              "and none has a word or a pattern of its list" % rule["text"]["entries"])
        return 1 if wrong else 0
    if len(argv) == 5 and argv[0] == "run":
        return run(argv[1].rstrip("/"), argv[2], argv[3].rstrip("/"), argv[4])
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
