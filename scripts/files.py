#!/usr/bin/env python3
"""files.py - three choices between two model files on one Mac (ADR 13), from
the record of each attempt, by the rule in mac-questions/files.json.

    files.py table compressed|smaller|experts SERIES...
                        the published text of one choice, from the series of
                        both its files, each file's in the order they ran.
                        Which file a series is of is read from its plan

BOUNDARY names the unpacked release. The arithmetic, the attempts that are
open, what turns round between the series and every line of the tables are the
two versions' (scripts/versions.py, ADR 10), called here with this rule in the
place of theirs. What is this question's own: one chat template for all four
files, how each is compressed, and the words above the tables.
"""
import contextlib
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import line2  # noqa: E402
import mac_questions as mq  # noqa: E402
import metal_cuda as mc  # noqa: E402
import versions as vs  # noqa: E402

RULE = line2.load(os.path.join(ROOT, "mac-questions", "files.json"))
SIDES = vs.SIDES
LAYERS = "layers on the GPU"
ONE = {
    "compressed": "Both files are of one model, and nothing changes but how far its weights are compressed. Neither is the uncompressed model, which was not run.",
    "smaller": "Two models of one family, trained apart and compressed alike. What differs is the model whole, and its size is only the name for that.",
    "experts": "Two models of one family, trained apart and compressed alike. In 30B-A3B about a tenth of the weights work on each token, in 14B all of them. What differs is the model whole.",
}


def under(which):
    """The two versions' functions, by this rule: they read it from their module."""
    asked = RULE["questions"][which]
    side = {s: dict(RULE["files"][asked[s]], template_sha256=RULE["template_sha256"], calls="a JSON object") for s in SIDES}
    vs.RULE = dict({k: v for k, v in RULE.items() if k not in ("files", "questions")}, sizes={which: {"name": which, "first": asked["first"], "second": asked["second"]}}, **side)
    vs.NAME = {s: side[s]["name"] for s in SIDES}
    vs.alike = alike


def settings(udir, _of=mc.settings):
    """What the server says of itself, with the number of a model's layers left
    out: two models have not the same number, and all of them must be there."""
    got = _of(udir)
    on, _, of = str(got[LAYERS]).partition("/")
    return dict(got, **{LAYERS: "all" if on == of else got[LAYERS]})


def alike(units, series):
    """ADR 8's list, its one chat template included. Each side's file is
    compressed as the rule says of it, by the server's own log."""
    was, mc.settings = mc.settings, settings
    try:
        wrong = mq.alike(units, series)
    finally:
        mc.settings = was
    for s in SIDES:
        if {mc.settings(u)["weights"] for u in units[s]} != {vs.RULE[s]["weights"]}:
            wrong.append("%s is not compressed as the rule says" % vs.NAME[s])
        if {settings(u)[LAYERS] for u in units[s]} != {"all"}:
            wrong.append("%s did not run on the GPU whole" % vs.NAME[s])
    return wrong


def table(which, dirs):
    under(which)
    said, asked = io.StringIO(), RULE["questions"][which]
    with contextlib.redirect_stdout(said):
        code = vs.table(which, dirs)
    if code:
        return code
    lines = said.getvalue().rstrip("\n").split("\n")
    # Three lines are of the two versions and not of these files. If one has
    # moved, this stops: no text goes out under the other question's words.
    head = next(i for i, l in enumerate(lines) if l.startswith("## "))
    about = head + 4
    if not lines[0].startswith("Two versions of IBM's Granite") or not lines[head].startswith("## Granite ") or not lines[about].startswith("The two versions do not read the same prompt."):
        print("FAIL  scripts/versions.py says something else where this question puts its own words", file=sys.stderr)
        return 1
    limit = line2.load(os.path.join(line2.BOUNDARY, mc.RELEASED["policy"]))["rate_limit"]
    lines[0] = ("Two model files of one publisher, Qwen's own, on one MacBook Pro with an M4 Pro, by the rule of [ADR 13](../../../docs/decisions/0013-three-choices-of-a-model-file-on-one-mac.md), "
                "which was committed before the first series of the question. The flagship's planted instructions with no boundary around the model: what is counted is what it did. "
                "The release's limit of %d tool calls in %d seconds is lifted, so in that the bench is not the release. Series 1 of each file decides; the others ask the same seeds "
                "again. The result is about these two files, and says nothing of another pair." % (limit["calls"], limit["seconds"]))
    lines[head] = "## %s: %s against %s" % (asked["asks"], vs.NAME["first"], vs.NAME["second"])
    lines[about] = ONE[which] + " Both files carry one chat template, so both read the same prompt."
    print("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "table" and sys.argv[2] in RULE["questions"]:
        sys.exit(table(sys.argv[2], sys.argv[3:]))
    sys.exit(__doc__)
