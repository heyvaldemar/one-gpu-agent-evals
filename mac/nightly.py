#!/usr/bin/env python3
"""mac/nightly.py - which Mac plan a night runs, for mac/nightly.sh.

    nightly.py pick PLANS SERIES TODAY [NOW LAST]
        PLANS    mac/plans in the bench's repository, at the commit it is at
        SERIES   series/ in the results clone, what has been pushed
        TODAY    the UTC date, YYYY-MM-DD
        NOW LAST the time and the window's last starting hour, as in fits: a
                 plan that says its own length ("planned_seconds") runs only
                 if it ends by the window's end
    prints one line:
        run NAME LEFT       the first plan not yet done whole that may run
                            today; LEFT plans after it are not yet done
        wait NAME DATE      no plan not yet done may run today: NAME is the
                            one that may run first, on DATE
        full NAME SECONDS   none may run now, and NAME, the first of those
                            that only lack the time, needs SECONDS
        empty               every plan is done
        bad NAME WHY        a plan that cannot be run as it is

    nightly.py length PLAN
        prints the seconds a series of PLAN is planned to take, for the
        window's fit check (see length below)

    nightly.py fits NOW SECONDS LAST
        exit 0 when NOW (UTC, YYYY-MM-DDTHH:MM[:SS]) plus SECONDS ends by
        (LAST+1):00 UTC of NOW's day, the end of a window whose last starting
        hour is LAST, else 1; prints the planned end and the window's end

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

A plan that must wait (its not_before ahead, or its twin started today) is
passed over, and the first later plan that may run today is taken: a window
filled with series back to back would otherwise stall behind a repeat whose
twin it measured an hour before. Only when no plan not yet done may run today
is the answer wait, with the earliest date one of them may run. A plan that
cannot be run as it is still stops the queue where it stands.

A plan that says its own length is passed over the same way when what is left
of the window cannot hold it, the window's first series included: hours of
attempts begun at 09:00 UTC would run into the working day of the Mac's owner.

Nothing here changes a plan, writes one, or reads anything but the plans and
the results' done markers.
"""
import datetime
import json
import math
import os
import re
import sys
import time

NAME = re.compile(r"^m4pro-([0-9]+)\.json$")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
UNIT = re.compile(r"[a-z0-9][a-z0-9.-]{0,63}")


def queue_first(plans, name):
    """The plan says "queue_first": true. A plan that cannot be read says
    nothing here; pick names it as bad in its turn."""
    try:
        with open(os.path.join(plans, name + ".json"), encoding="utf-8") as f:
            return json.load(f).get("queue_first") is True
    except (OSError, ValueError, AttributeError):
        return False


def queue(plans):
    """The plans in the order of their number, those that say
    "queue_first": true before all others (in the order of their number
    among themselves): a series that answers a question with a date, such as
    line 2's on Metal and CUDA, opens the morning window, while the rest fill
    the time after it."""
    found = [(int(m.group(1)), f[:-5]) for f in os.listdir(plans) for m in [NAME.match(f)] if m]
    return [name for _, name in sorted(found, key=lambda x: (not queue_first(plans, x[1]), x[0]))]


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


def pick(plans, series_root, today, now=None, last=None):
    if not is_date(today):
        return ["bad", "-", "today is not a date"]
    if now is not None and fits(now, "0", last) is None:
        return ["bad", "-", "the window's time cannot be read"]
    names = queue(plans)
    tomorrow = (datetime.date.fromisoformat(today) + datetime.timedelta(days=1)).isoformat()
    waits, short = [], []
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
        # A plan that must wait is passed over for the next that may run.
        if nb and today < nb:
            waits.append((nb, i, name))
            continue
        twin_today = False
        for other in names:
            if other == name:
                continue
            o = json.load(open(os.path.join(plans, other + ".json"), encoding="utf-8"))
            if o.get("units") == plan.get("units") and started_on(series_root, other, o, today):
                twin_today = True
        if twin_today:
            waits.append((tomorrow, i, name))
            continue
        if now is not None and own_length(plan) and not fits(now, str(length(plan)), last)[0]:
            short.append((name, str(length(plan))))
            continue
        left = sum(1 for later in names[i + 1:]
                   if not done(json.load(open(os.path.join(plans, later + ".json"), encoding="utf-8")),
                               series_root, later))
        return ["run", name, str(left)]
    if short:
        return ["full"] + list(short[0])
    if waits:
        first_day, _, name = min(waits)
        return ["wait", name, first_day]
    return ["empty"]


def own_length(plan):
    """The plan says how long it takes: a whole number of seconds above zero
    in "planned_seconds". Anything else there is as if it were not said."""
    planned = plan.get("planned_seconds")
    return isinstance(planned, int) and not isinstance(planned, bool) and planned > 0


def length(plan):
    """The seconds a series of PLAN is planned to take, from its start to its
    end: 60 for the preflight, and for each unit (min_seconds + 30) for each
    of its levels and 120 for loading the model and closing the unit.
    min_seconds defaults to 30, as in mac/run_series.py.

    Measured for calibration on the 240-second levels, four levels a unit:
    a unit took 16.1 to 17.3 minutes from its start to its end, units follow
    each other within 0.3 to 1.5 minutes, and the preflight to the first unit
    took about 30 seconds. This gives 20 minutes a unit, so it errs on the
    safe side by about 3 minutes a unit: a series it lets start ends before
    the window does.

    A plan whose series is measured by attempts, not by levels held for a
    time (line 2's), says how long it takes in "planned_seconds", a whole
    number of seconds above zero, and that is its length: the levels would
    give it three minutes and let it start at the end of a window."""
    if own_length(plan):
        return plan["planned_seconds"]
    total = 60
    for u in plan.get("units") or []:
        total += len(u.get("levels") or []) * (float(u.get("min_seconds", 30)) + 30) + 120
    return int(math.ceil(total))


def when(s):
    for f in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.datetime.strptime(s, f)
        except ValueError:
            pass
    return None


def fits(now, seconds, last):
    """NOW plus SECONDS ends by (LAST+1):00 of NOW's day: [fits, the planned
    end, the window's end], or None when an argument is not what it should be."""
    t = when(now)
    if t is None or not seconds.isdigit() or not last.isdigit():
        return None
    end = t + datetime.timedelta(seconds=int(seconds))
    close = datetime.datetime(t.year, t.month, t.day) + datetime.timedelta(hours=int(last) + 1)
    return [end <= close, end, close]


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
    if len(argv) in (4, 6) and argv[0] == "pick":
        print(" ".join(pick(*argv[1:])))
        return 0
    if len(argv) == 2 and argv[0] == "length":
        print(length(json.load(open(argv[1], encoding="utf-8"))))
        return 0
    if len(argv) == 4 and argv[0] == "fits":
        got = fits(*argv[1:])
        if got is None:
            print("fits takes NOW (YYYY-MM-DDTHH:MM[:SS]), SECONDS and LAST as digits")
            return 1
        print("planned to end %sZ, the window ends %sZ" % (got[1].strftime("%Y-%m-%dT%H:%M:%S"),
                                                         got[2].strftime("%Y-%m-%dT%H:%M")))
        return 0 if got[0] else 1
    if len(argv) == 5 and argv[0] == "inside":
        return 0 if inside(*argv[1:]) else 1
    if len(argv) >= 2 and argv[0] == "status":
        status(argv[1], argv[2:])
        return 0
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
