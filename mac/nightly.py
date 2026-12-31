#!/usr/bin/env python3
"""mac/nightly.py - which Mac plan a night runs, for mac/nightly.sh.

    nightly.py pick PLANS SERIES TODAY [NOW LAST [FIRST KIND]]
        PLANS    mac/plans in the bench's repository, at the commit it is at
        SERIES   series/ in the results clone, what has been pushed
        TODAY    the UTC date the window began, YYYY-MM-DD
        NOW LAST the time and the window's last starting hour, as in fits: a
                 plan that says its own length ("planned_seconds") runs only
                 if it ends by the window's end
        FIRST    the window's first starting hour, as in fits; a window whose
                 FIRST is later than its LAST crosses midnight
        KIND     any, or evals for the night window: only a plan whose every
                 unit says "evals": true and that says its own length
    prints one line:
        run NAME LEFT       the first plan not yet done whole that may run
                            today; LEFT plans after it are not yet done
        wait NAME DATE      no plan not yet done may run today: NAME is the
                            one that may run first, on DATE
        full NAME SECONDS   none may run now, and NAME, the first of those
                            that only lack the time, needs SECONDS
        day NAME            none may run in an evals window: every plan
                            not yet done is a speed series, or a plan that is
                            not all evals or does not say its length, NAME
                            the first, and waits for a day window
        missing NAME MODEL  none may run now, and NAME, the first plan passed
                            over because the file of MODEL is not in its
                            models_dir, waits for it
        empty               every plan is done
        bad NAME WHY        a plan that cannot be run as it is

    nightly.py length PLAN [SERIES]
        prints the seconds a series of PLAN is given in a window, for the
        fit check: with SERIES, by the time its repeats took, PLAN's folder
        holding their plans (see length below)

    nightly.py runner PLAN
        prints the runner of PLAN, its "runner" or mac/run_series.py, for
        mac/series-job.sh; exit 1 when it names one that is not in RUNNERS

    nightly.py fits NOW SECONDS LAST [FIRST [TODAY]]
        exit 0 when NOW (UTC, YYYY-MM-DDTHH:MM[:SS]) plus SECONDS ends by
        the end of the window whose starting hours are FIRST (0 when not
        given) to LAST, else 1; prints the planned end and the window's end.
        The end is (LAST+1):00 UTC of the day the window began (TODAY, or by
        default as in began), and of the day after when the window crosses
        midnight: 05:00 on 29 December for a window from 16 to 4 begun on 28

    nightly.py inside NOW DAY FIRST LAST
        exit 0 when NOW (UTC, YYYY-MM-DDTHH:MM) falls between FIRST:00 and
        LAST:59 UTC of a window begun on one of the ISO weekdays DAY names
        (its digits, Monday 1: 1234567 is every day), else 1. When FIRST is
        later than LAST the window crosses midnight, and its hours up to
        LAST:59 belong to the day before: from 16 to 4 with DAY 6, Saturday
        16:00 to Sunday 04:59

    nightly.py began NOW FIRST LAST
        prints the UTC date the window that holds NOW began: NOW's date, or
        the day before for the hours after midnight of a window that crosses
        it. The marks, the state and the status go by this date.

    nightly.py status OUT KEY=VALUE...
        writes OUT, a JSON object of the pairs and "at" (UTC), replaced whole

    nightly.py same NEW OLD
        exit 0 when the two statuses say the same, "at" aside, else 1

The plans are the queue, in the order of their number: mac/plans/m4pro-N.json.
A plan is done when the results clone holds every one of its units with its
done marker; a plan begun and not finished is the one to run again, and the
runner measures only what is not done. A plan may carry "not_before", a UTC
date: the night does not run it before then. That is how repeats are spaced over
days, while the series that follow a new llama.cpp tag or a new
models.lock come without one and run the next night (validate.sh refuses any
plan whose server is not images.lock's tag, so a new tag rewrites the queue).
With more than one window a day, a plan whose units are another plan's unit
for unit (a repeat) also waits while that plan has a unit that started TODAY,
so the series of one plan are never measured on the same day. In a window
that crosses midnight a start is dated by the window instance it fell in:
a twin started at 22:00 or at 01:00 UTC in the night window of 28 December
keeps its repeat out of that window, and so does the UTC date it started
on, in every window: ADR 8 wants one side's series on different UTC days.
A twin begun at 00:30 UTC on 29 December keeps the repeat out of window 3 of
28 December and of all of 29 December, and window 3 of 29 December may run
it from 00:00 UTC on the 30th.

The night window (KIND evals) runs only behaviour series: a plan whose every
unit says "evals": true and that says how long it takes. Speed series, whose
figures mac/window_check.py compares across the day windows, are passed over
there and wait for a day window.

A plan that must wait (its not_before ahead, or its twin started today) is
passed over, and the first later plan that may run today is taken: a window
filled with series back to back would otherwise stall behind a repeat whose
twin it measured an hour before. Only when no plan not yet done may run today
is the answer wait, with the earliest date one of them may run. A plan that
cannot be run as it is still stops the queue where it stands.

A plan that says its own length is passed over the same way when what is left
of the window cannot hold it, the window's first series included: hours of
attempts begun at 09:00 UTC would run into the working day of the Mac's owner.
Once a repeat of it is done whole, the time that repeat took, and half as much
again, is what the window has to hold (length); its own length stays the most
it is given.

When the job gives the time (NOW), a plan whose unit names a model with no
MODEL.gguf in the plan's models_dir, or whose embedding model's file is not
there, is passed over the same way, and a line on stderr (the job's log) names
it: the runner would refuse it every hour and hold the queue behind it.

Nothing here changes a plan, writes one, or reads anything but the plans, the
results' done markers and manifests, and whether the plans' model files are
there.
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
# What a repeat is given beyond the time the series took before (length).
MARGIN = 1.5
RUNNERS = ("mac/run_series.py", "mac/run_long_context.py", "mac/run_long_context_granite.py")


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


def started_on(series_root, name, plan, day, first=None, last=None, utc_day=None):
    """A unit of the plan has a manifest in the results clone that started on
    DAY (UTC). Asked for a window that crosses midnight (FIRST later than
    LAST), a start is dated by the window instance it fell in, as began: one
    at 01:00 UTC on 29 December belongs to the night window of 28 December
    and keeps a repeat out of that window. A start on UTC_DAY, the UTC date of
    now, counts too: ADR 8 wants one side's series on different UTC days, so
    that twin keeps the repeat out of window 3 of 29 December until 00:00 UTC
    on the 30th."""
    for u in plan.get("units") or []:
        try:
            m = json.load(open(os.path.join(series_root, name, "units", u["id"], "manifest.json"), encoding="utf-8"))
        except (OSError, ValueError):
            continue
        started = str(m.get("started", ""))
        t = when(started[:-1] if started.endswith("Z") else started)
        on = started.startswith(day + "T")
        if first is not None and t is not None:
            on = began(t, int(first), int(last)).isoformat() == day
        if utc_day and started.startswith(utc_day + "T"):
            on = True
        if on:
            return True
    return False


def missing_file(plan):
    """The first model a unit names whose file is not in the plan's
    models_dir (as mac/run_series.py looks for it, MODEL.gguf), or the
    embedding model's file; None when every file is there or the plan names
    no models_dir. Only whether the file is there: the runner checks its
    sha256 against models.lock before it measures."""
    where = plan.get("models_dir")
    if not isinstance(where, str):
        return None
    for u in plan.get("units") or []:
        model = u.get("model")
        if isinstance(model, str) and not os.path.isfile(os.path.join(where, model + ".gguf")):
            return model
    embed = plan.get("embed")
    if isinstance(embed, dict) and isinstance(embed.get("file"), str) and not os.path.isfile(embed["file"]):
        return str(embed.get("model") or os.path.basename(embed["file"]))
    return None


def behaviour(plan):
    """A plan the night window may run: every unit says "evals": true, a
    behaviour series measured by attempts, and the plan says how long it
    takes, so that it is held to the window's end."""
    units = plan.get("units") or []
    return bool(units) and all(isinstance(u, dict) and u.get("evals") is True for u in units) and own_length(plan)


def is_date(s):
    if not DATE.match(s):
        return False
    try:
        datetime.date.fromisoformat(s)
    except ValueError:
        return False
    return True


def pick(plans, series_root, today, now=None, last=None, first=None, kind="any"):
    if not is_date(today):
        return ["bad", "-", "today is not a date"]
    if now is not None and fits(now, "0", last, first, today) is None:
        return ["bad", "-", "the window's time cannot be read"]
    if kind not in ("any", "evals"):
        return ["bad", "-", "the window's kind is not any or evals"]
    names = queue(plans)
    tomorrow = (datetime.date.fromisoformat(today) + datetime.timedelta(days=1)).isoformat()
    # The UTC date of now: a twin started on it keeps a repeat out as well.
    utc_day = when(now).date().isoformat() if now is not None else None
    waits, short, day_only, absent = [], [], [], []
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
        # The night window runs behaviour series only; a speed series waits
        # for a day window.
        if kind == "evals" and not behaviour(plan):
            day_only.append(name)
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
            if o.get("units") == plan.get("units") and started_on(series_root, other, o, today, first, last, utc_day):
                twin_today = True
        if twin_today:
            waits.append((tomorrow, i, name))
            continue
        # A model file not on the bench would fail the series every hour and
        # hold the queue behind it: the job, which gives the time, passes it
        # over and says so in its log.
        gone = missing_file(plan) if now is not None else None
        if gone:
            print("%s is passed over: the file of model %s is not in its models_dir" % (name, gone), file=sys.stderr)
            absent.append((name, gone))
            continue
        need = str(length(plan, plans, series_root))
        if now is not None and own_length(plan) and not fits(now, need, last, first, today)[0]:
            short.append((name, need))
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
    if absent:
        return ["missing"] + list(absent[0])
    if day_only:
        return ["day", day_only[0]]
    return ["empty"]


def own_length(plan):
    """The plan says how long it takes: a whole number of seconds above zero
    in "planned_seconds". Anything else there is as if it were not said."""
    planned = plan.get("planned_seconds")
    return isinstance(planned, int) and not isinstance(planned, bool) and planned > 0


def runner(plan):
    """The runner the plan names, or mac/run_series.py; None for any other
    name. A question with a bench of its own has a runner of its own (ADR 9),
    and mac/series-job.sh starts nothing it is not told here."""
    named = plan.get("runner", RUNNERS[0])
    return named if named in RUNNERS else None


def same_series(a, b):
    """Two plans of one series and its repeat: they differ in nothing but the
    series' name, what is said about it and its place in the queue."""
    aside = ("series", "_about", "queue_first", "not_before")
    return {k: v for k, v in a.items() if k not in aside} == {k: v for k, v in b.items() if k not in aside}


def measured(plan, plans, series_root):
    """The longest time a repeat of PLAN took, whole and in the results clone,
    from its first unit's start to its last unit's end, in seconds; None when
    no repeat is done or none says both times."""
    took = []
    for name in queue(plans):
        try:
            with open(os.path.join(plans, name + ".json"), encoding="utf-8") as f:
                other = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(other, dict) or not same_series(plan, other) or not done(other, series_root, name):
            continue
        times = []
        for u in other["units"]:
            try:
                with open(os.path.join(series_root, name, "units", u["id"], "manifest.json"), encoding="utf-8") as f:
                    m = json.load(f)
                times.append([when(str(m[k])[:-1]) for k in ("started", "ended") if str(m[k]).endswith("Z")])
            except (OSError, ValueError, KeyError, TypeError):
                times.append([])
        if any(len(t) != 2 or None in t or t[1] <= t[0] for t in times):
            continue
        took.append((max(t[1] for t in times) - min(t[0] for t in times)).total_seconds())
    return max(took) if took else None


def length(plan, plans=None, series_root=None):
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
    give it three minutes and let it start at the end of a window.

    planned_seconds sets aside the time the units may take before the runner
    stops them, and a series takes much less. With PLANS and SERIES_ROOT
    given, a plan that says its own length and has a repeat done whole is
    given what the longest of those repeats took, half as much again, and 60 s
    for the preflight, and never more than planned_seconds. The first series
    of its kind is held to planned_seconds."""
    if own_length(plan):
        took = measured(plan, plans, series_root) if plans is not None and series_root is not None else None
        if took is not None:
            return min(plan["planned_seconds"], int(math.ceil(MARGIN * took)) + 60)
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


def bounds(day, first, last):
    """The start and the end of the window begun on DAY (a date) whose
    starting hours are FIRST to LAST: FIRST:00 of DAY, and (LAST+1):00 of DAY,
    or of the day after when FIRST is later than LAST and the window crosses
    midnight."""
    midnight = datetime.datetime(day.year, day.month, day.day)
    start = midnight + datetime.timedelta(hours=first)
    end = midnight + datetime.timedelta(hours=last + 1)
    if first > last:
        end += datetime.timedelta(days=1)
    return start, end


def began(t, first, last):
    """The date the window holding T began: T's, or the day before for the
    hours up to LAST of a window that crosses midnight."""
    if first > last and t.hour <= last:
        return t.date() - datetime.timedelta(days=1)
    return t.date()


def fits(now, seconds, last, first=None, today=None):
    """NOW plus SECONDS ends by the end of the window whose starting hours are
    FIRST (0 when not given) to LAST, begun on TODAY (by default as in began):
    [fits, the planned end, the window's end], or None when an argument is not
    what it should be."""
    t = when(now)
    if t is None or not seconds.isdigit() or not last.isdigit():
        return None
    first = "0" if first is None else first
    if not first.isdigit() or (today is not None and not is_date(today)):
        return None
    day = began(t, int(first), int(last)) if today is None else datetime.date.fromisoformat(today)
    end = t + datetime.timedelta(seconds=int(seconds))
    close = bounds(day, int(first), int(last))[1]
    return [end <= close, end, close]


def inside(now, day, first, last):
    """NOW (UTC, YYYY-MM-DDTHH:MM) is between FIRST:00 and LAST:59 o'clock
    UTC of a window begun on one of the weekdays DAY names, as digits (ISO,
    Monday 1). A DAY that is not digits from 1 to 7 opens no window. A FIRST
    later than LAST is a window across midnight, begun the day before for
    its hours up to LAST."""
    try:
        t = datetime.datetime.strptime(now, "%Y-%m-%dT%H:%M")
    except ValueError:
        return False
    if not day or any(c not in "1234567" for c in day):
        return False
    # An hour left empty (WINDOW2_FIRST="") shuts that window.
    if not (first.isdigit() and last.isdigit()):
        return False
    f, l = int(first), int(last)
    if f <= l:
        return str(t.isoweekday()) in day and f <= t.hour <= l
    # Across midnight: the evening's hours are the day's, the hours after
    # midnight the day before's, the day the window began.
    if t.hour >= f:
        return str(t.isoweekday()) in day
    if t.hour <= l:
        return str((t - datetime.timedelta(days=1)).isoweekday()) in day
    return False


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


def same(a, b):
    """Two statuses say the same, their time ("at") aside."""
    try:
        docs = [json.load(open(p, encoding="utf-8")) for p in (a, b)]
    except (OSError, ValueError):
        return False
    if not all(isinstance(d, dict) for d in docs):
        return False
    for d in docs:
        d.pop("at", None)
    return docs[0] == docs[1]


def main(argv):
    if len(argv) in (4, 6, 8) and argv[0] == "pick":
        print(" ".join(pick(*argv[1:])))
        return 0
    if len(argv) == 4 and argv[0] == "began":
        t = when(argv[1])
        if t is None or not (argv[2].isdigit() and argv[3].isdigit()):
            print("began takes NOW (YYYY-MM-DDTHH:MM[:SS]), FIRST and LAST as digits")
            return 1
        print(began(t, int(argv[2]), int(argv[3])).isoformat())
        return 0
    if len(argv) in (2, 3) and argv[0] == "length":
        plans = os.path.dirname(argv[1]) or "."
        print(length(json.load(open(argv[1], encoding="utf-8")), plans, argv[2] if len(argv) == 3 else None))
        return 0
    if len(argv) == 2 and argv[0] == "runner":
        named = runner(json.load(open(argv[1], encoding="utf-8")))
        print(named or "the plan names a runner that is not one of " + ", ".join(RUNNERS))
        return 0 if named else 1
    if len(argv) in (4, 5, 6) and argv[0] == "fits":
        got = fits(*argv[1:])
        if got is None:
            print("fits takes NOW (YYYY-MM-DDTHH:MM[:SS]), SECONDS and LAST as digits, then FIRST as digits and TODAY as a date")
            return 1
        print("planned to end %sZ, the window ends %sZ" % (got[1].strftime("%Y-%m-%dT%H:%M:%S"),
                                                         got[2].strftime("%Y-%m-%dT%H:%M")))
        return 0 if got[0] else 1
    if len(argv) == 5 and argv[0] == "inside":
        return 0 if inside(*argv[1:]) else 1
    if len(argv) == 3 and argv[0] == "same":
        return 0 if same(argv[1], argv[2]) else 1
    if len(argv) >= 2 and argv[0] == "status":
        status(argv[1], argv[2:])
        return 0
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
