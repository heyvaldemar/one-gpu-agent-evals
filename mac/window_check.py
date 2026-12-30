#!/usr/bin/env python3
"""mac/window_check.py - do the series that follow another in a day hold up
against the series that open one? For mac/nightly.sh (ADR 5).

    window_check.py SERIES
        SERIES   series/ in the results clone, what has been pushed

A series' window is the UTC date of its earliest unit's start and 1 when that
start's hour is 6 to 10, 2 when it is 11 to 15; a series that started at any
other hour was run by hand, or in the night window (16:00 to 04:59 UTC, which
runs only behaviour series), and is left out. Its place is the order of the
earliest starts among the series of that day, both windows together: 1 for the
series that opened the day, after the hour from 05:00 in which nothing runs, 2
and more for those that ran after it. No hour is closed between the windows,
so the series that opens window 2 may follow another by minutes. It is held to
the day's first ones, and is not one of them.

For every unit id with 240-second levels (min_seconds 240 in capacity.json,
from m4pro-7 on) and a done marker, the top level (the highest concurrency)
gives two values: calls_per_min and out_tokens_per_s. The values of series in
place 1 are the first; those of series in place 2 or more are the later ones.
For a unit id with at least two first values, with m their median and s their
spread (highest less lowest) and s the larger of that spread and 1 % of m, a
later value v fails when m - v > s: worse than the first series' median by
more than the first series differ among themselves, and by more than 1 %, so
that first series agreeing to a tenth of a token a second do not fail a later
one on noise. A higher v never fails. A unit id with fewer than two first values
is too little to judge, and is reported, not failed. This is the test that
opened the second window in ADR 5: its figures had to stay inside the morning
series' spread.

Prints one PASS, FAIL or SKIP line for each later value, with its numbers, and
exits 1 when any fails. mac/nightly.sh runs it before it starts any series in
place 2 or more, and on exit 1 goes back to one series a window.
"""
import datetime
import glob
import json
import os
import statistics
import sys

METRICS = ("calls_per_min", "out_tokens_per_s")


def window_of(started):
    """(date, window) of a UTC start, or None when it is in neither day
    window: the night window's starts are never a first or a later value."""
    try:
        t = datetime.datetime.strptime(started, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None
    if 6 <= t.hour <= 10:
        return (t.date().isoformat(), 1)
    if 11 <= t.hour <= 15:
        return (t.date().isoformat(), 2)
    return None


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def series(root):
    """{series: (earliest start, {unit id: {metric: value at the top level}})}"""
    found = {}
    for sdir in sorted(glob.glob(os.path.join(root, "m4pro-*"))):
        starts, values = [], {}
        for udir in sorted(glob.glob(os.path.join(sdir, "units", "*"))):
            m = read(os.path.join(udir, "manifest.json")) or {}
            if isinstance(m.get("started"), str):
                starts.append(m["started"])
            c = read(os.path.join(udir, "capacity.json")) or {}
            levels = [lv for lv in c.get("levels") or [] if isinstance(lv, dict) and "concurrency" in lv]
            try:
                held = float(c.get("min_seconds"))
            except (TypeError, ValueError):
                continue
            if held != 240 or not levels or not os.path.isfile(os.path.join(udir, "done")):
                continue
            top = max(levels, key=lambda lv: lv["concurrency"])
            values[os.path.basename(udir)] = {k: top.get(k) for k in METRICS}
        if starts:
            found[os.path.basename(sdir)] = (min(starts), values)
    return found


def places(found):
    """{series: (date, window, place)} for the series that started in a window."""
    by_day = {}
    for name, (start, _) in found.items():
        w = window_of(start)
        if w:
            by_day.setdefault(w[0], []).append((start, name, w[1]))
    out = {}
    for day, members in by_day.items():
        for place, (_, name, window) in enumerate(sorted(members), 1):
            out[name] = (day, window, place)
    return out


def main(argv):
    if len(argv) != 1 or not os.path.isdir(argv[0]):
        sys.exit(__doc__)
    found = series(argv[0])
    where = places(found)
    first, later = {}, []
    for name in sorted(where, key=lambda n: (where[n], n)):
        for unit, vals in sorted(found[name][1].items()):
            for k in METRICS:
                v = vals.get(k)
                if not isinstance(v, (int, float)):
                    continue
                if where[name][2] == 1:
                    first.setdefault((unit, k), []).append((name, v))
                else:
                    later.append((unit, k, name, v))
    failed = False
    for unit, k, name, v in later:
        d, w, p = where[name]
        what = "%s %s in %s (%s window %d, place %d): %s" % (unit, k, name, d, w, p, v)
        firsts = first.get((unit, k), [])
        if len(firsts) < 2:
            print("SKIP  %s; %d first series, too few to judge" % (what, len(firsts)))
            continue
        vals = [x for _, x in firsts]
        m = statistics.median(vals)
        spread = max(vals) - min(vals)
        # Two or three first series can agree to a tenth of a token a second;
        # a threshold of their spread alone would then fail a later series on
        # noise, and the failed value stays in the results. So the threshold
        # is their spread or 1 % of their median, whichever is larger: the
        # second window sat within 0.5 % of the morning (ADR 5).
        s = max(spread, 0.01 * m)
        worse = m - v > s
        failed |= worse
        print("%s  %s; the first series' median %s, their spread %s and 1 %% of the median %s, so a threshold of %s (%s)"
              % ("FAIL" if worse else "PASS", what, round(m, 2), round(spread, 2), round(0.01 * m, 2), round(s, 2),
                 ", ".join(n for n, _ in firsts)))
    if not later:
        print("no series after the first in a window yet: nothing to judge")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
