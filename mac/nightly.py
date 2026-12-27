#!/usr/bin/env python3
"""mac/nightly.py - which Mac plan a night runs, for mac/nightly.sh.

    nightly.py pick PLANS SERIES TODAY
        PLANS    mac/plans in the bench's repository, at the commit it is at
        SERIES   series/ in the results clone, what has been pushed
        TODAY    the UTC date, YYYY-MM-DD
    prints one line:
        run NAME LEFT       the first plan not yet done whole, due today;
                            LEFT plans after it are not yet done
        wait NAME DATE      the first plan not yet done is not due before DATE,
                            or its units are a plan's measured TODAY
        empty               every plan is done
        bad NAME WHY        a plan that cannot be run as it is

    nightly.py inside NOW DAY FIRST LAST
        exit 0 when NOW (UTC, YYYY-MM-DDTHH:MM) falls on one of the ISO
        weekdays DAY names (its digits, Monday 1: 123456 is Monday to Saturday)
        between FIRST:00 and LAST:59 UTC, else 1

    nightly.py status OUT KEY=VALUE...
        writes OUT, a JSON object of the pairs and "at" (UTC), replaced whole

The plans are the queue, in the order of their number: mac/plans/m4pro-N.json.
A plan is done when the results clone holds every one of its units with its
done marker; a plan begun and not finished is the one to run again, and the
runner measures only what is not done. A plan may carry "not_before", a UTC
date: the night does not run it before then. That is how repeats are spaced over
days, while the series that follow a new llama.cpp tag or a new
models.lock come without one and run the next night (validate.sh refuses any
plan whose server is not images.lock's tag, so a new tag rewrites the queue).
With two windows a day, a plan whose units are another plan's unit for unit
(a repeat) also waits while that plan has a unit that started TODAY, so the
series of one plan are never measured on the same day.

Nothing here changes a plan, writes one, or reads anything but the plans and
the results' done markers.
"""
import datetime
import json
import os
import re
import sys
import time

NAME = re.compile(r"^m4pro-([0-9]+)\.json$")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
UNIT = re.compile(r"[a-z0-9][a-z0-9.-]{0,63}")


def queue(plans):
    """The plans in the order of their number."""
    found = [(int(m.group(1)), f[:-5]) for f in os.listdir(plans) for m in [NAME.match(f)] if m]
    return [name for _, name in sorted(found)]


def done(plan, series_root, name):
    """Every unit of the plan is in the results clone with its done marker."""
    units = plan.get("units") or []
    return bool(units) and all(
        os.path.isfile(os.path.join(series_root, name, "units", u["id"], "done")) for u in units)


def started_on(series_root, name, plan, day):
    """A unit of the plan has a manifest in the results clone that started on
    DAY (UTC)."""
    for u in plan.get("units") or []:
        try:
            m = json.load(open(os.path.join(series_root, name, "units", u["id"], "manifest.json"), encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(m.get("started", "")).startswith(day + "T"):
            return True
    return False


def is_date(s):
    if not DATE.match(s):
        return False
    try:
        datetime.date.fromisoformat(s)
    except ValueError:
        return False
    return True


def pick(plans, series_root, today):
    if not is_date(today):
        return ["bad", "-", "today is not a date"]
    names = queue(plans)
    for i, name in enumerate(names):
        try:
            plan = json.load(open(os.path.join(plans, name + ".json"), encoding="utf-8"))
        except (OSError, ValueError):
            return ["bad", name, "the plan cannot be read"]
        if plan.get("series") != name:
            return ["bad", name, "the plan's series is not its file's name"]
        # A unit's id becomes a path in the results clone: a plain name only.
        if not all(isinstance(u, dict) and isinstance(u.get("id"), str) and UNIT.fullmatch(u["id"])
                   for u in plan.get("units") or []):
            return ["bad", name, "a unit's id is not a plain name"]
        if done(plan, series_root, name):
            continue
        nb = plan.get("not_before", "")
        if nb and not is_date(nb):
            return ["bad", name, "not_before is not a date"]
        if nb and today < nb:
            return ["wait", name, nb]
        for other in names:
            if other == name:
                continue
            o = json.load(open(os.path.join(plans, other + ".json"), encoding="utf-8"))
            if o.get("units") == plan.get("units") and started_on(series_root, other, o, today):
                tomorrow = (datetime.date.fromisoformat(today) + datetime.timedelta(days=1)).isoformat()
                return ["wait", name, tomorrow]
        left = sum(1 for later in names[i + 1:]
                   if not done(json.load(open(os.path.join(plans, later + ".json"), encoding="utf-8")),
                               series_root, later))
        return ["run", name, str(left)]
    return ["empty"]


def inside(now, day, first, last):
    """NOW (UTC, YYYY-MM-DDTHH:MM) is on one of the weekdays DAY names, as
    digits (ISO, Monday 1), between FIRST:00 and LAST:59 o'clock UTC. A DAY
    that is not digits from 1 to 7 opens no window."""
    try:
        t = datetime.datetime.strptime(now, "%Y-%m-%dT%H:%M")
    except ValueError:
        return False
    if not day or any(c not in "1234567" for c in day):
        return False
    # An hour left empty (WINDOW2_FIRST="") shuts that window.
    if not (first.isdigit() and last.isdigit()):
        return False
    return str(t.isoweekday()) in day and int(first) <= t.hour <= int(last)


def status(out, pairs):
    doc = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    for p in pairs:
        key, sep, value = p.partition("=")
        if not sep or not re.fullmatch(r"[a-z_]{1,32}", key):
            raise SystemExit("status takes KEY=VALUE pairs, lowercase keys")
        doc[key] = value
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out + ".tmp", "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(out + ".tmp", out)


def main(argv):
    if len(argv) == 4 and argv[0] == "pick":
        print(" ".join(pick(argv[1], argv[2], argv[3])))
        return 0
    if len(argv) == 5 and argv[0] == "inside":
        return 0 if inside(*argv[1:]) else 1
    if len(argv) >= 2 and argv[0] == "status":
        status(argv[1], argv[2:])
        return 0
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
