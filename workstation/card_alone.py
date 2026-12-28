#!/usr/bin/env python3
"""card_alone.py UNIT_DIR... - exit 1 when a unit's card was not the series'
alone, from the unit's own records; exit 0 when every unit's was.

The host lends the card to the environment for a block (ADR 3), and the
environment's nvidia-smi sees the whole card, the host's own users included.
Two things in a unit's gpu-samples.csv would show another user:

  - in the first sample, taken before the server starts (the sampler starts
    first, and a small model loads within a second, so only the first is
    surely before it): more than BEFORE_MIB of the card's memory in use, or
    the card busier than BEFORE_UTIL;
  - inside the measured window (from the first measured call's start to the
    last one's end, in calls.jsonl; for a unit of evals, from the harness's
    start to its end, in client.json): the card's memory moving by more than
    SPREAD_MIB. llama-server takes its memory when it loads and keeps it; a
    second process on the card needs a context of its own, some hundreds of
    MiB, and shows as a step.

The thresholds come from the published line 1 and the gpt-oss series: before a
server the card held at most 2.7 GiB with the desktop, and inside a window it
moved by at most 109 MiB. A unit with no measured call or too few samples in
its window fails too: the check fails closed. A Mac's samples are not
nvidia-smi's and are not checked here.
"""
import csv
import datetime
import json
import os
import sys

BEFORE_MIB = 4096
BEFORE_UTIL = 10
BEFORE_SAMPLES = 1
SPREAD_MIB = 256
MIN_WINDOW_SAMPLES = 10


def samples(path):
    out = []
    with open(path, encoding="utf-8") as f:
        rows = csv.reader(f)
        head = [h.strip() for h in next(rows, [])]
        if "memory.used [MiB]" not in head:
            return None
        t, u, m = head.index("timestamp"), head.index("utilization.gpu [%]"), head.index("memory.used [MiB]")
        for row in rows:
            if len(row) != len(head):
                continue
            try:
                when = datetime.datetime.strptime(row[t].strip(), "%Y/%m/%d %H:%M:%S.%f")
            except ValueError:
                continue
            when = when.replace(tzinfo=datetime.timezone.utc).timestamp()
            try:
                out.append((when, float(row[u]), float(row[m])))
            except ValueError:
                continue
    return out


def window(path):
    lo = hi = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r.get("type") != "call" or r.get("level") is None:
                continue
            a, b = r["start_unix"], r["start_unix"] + r["s"]
            lo = a if lo is None else min(lo, a)
            hi = b if hi is None else max(hi, b)
    return lo, hi


def why_not(udir):
    """Why the card was not the unit's alone, or None."""
    gpath = os.path.join(udir, "gpu-samples.csv")
    if not os.path.isfile(gpath):
        return "no gpu-samples.csv"
    s = samples(gpath)
    if s is None:
        return None
    if len(s) < BEFORE_SAMPLES:
        return "fewer than %d samples" % BEFORE_SAMPLES
    first = s[:BEFORE_SAMPLES]
    if max(m for _, _, m in first) > BEFORE_MIB:
        return "%d MiB of the card in use before the server started" % max(m for _, _, m in first)
    if max(u for _, u, _ in first) > BEFORE_UTIL:
        return "the card %d%% busy before the server started" % max(u for _, u, _ in first)
    client = os.path.join(udir, "client.json")
    if os.path.isfile(client):
        with open(client, encoding="utf-8") as f:
            said = json.load(f)
        lo, hi = said.get("start_unix"), said.get("end_unix")
    else:
        lo, hi = window(os.path.join(udir, "calls.jsonl"))
    if lo is None:
        return "no measured call"
    inside = [m for t, _, m in s if lo <= t <= hi]
    if len(inside) < MIN_WINDOW_SAMPLES:
        return "%d samples inside the measured window" % len(inside)
    spread = max(inside) - min(inside)
    if spread > SPREAD_MIB:
        return "the card's memory moved by %d MiB inside the measured window" % spread
    return None


def main(argv):
    if not argv:
        sys.exit(__doc__.splitlines()[0])
    bad = 0
    for udir in argv:
        why = why_not(udir)
        name = os.path.join(os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(udir)))),
                            os.path.basename(os.path.abspath(udir)))
        if why:
            bad += 1
            print("FAIL  %s: the card was not the series' alone: %s" % (name, why))
        else:
            print("PASS  %s: the card was the series' alone" % name)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
