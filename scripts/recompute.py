#!/usr/bin/env python3
"""recompute.py - every published number, computed again from the records of
each call.

    recompute.py check OUT.json CALLS.jsonl   OUT.json must follow from CALLS.jsonl
    recompute.py table DIR                    one table from every series under DIR
    recompute.py set DIR                      line 1's table from a set of series under DIR
    recompute.py compare SERIES...            machines side by side, from the series named
    recompute.py units SERIES...              one line's units side by side, from its series

A series measured on a workstation is not signed by CI. What CI can do is
take the record of every call (loadgen/calls.py) and compute each level's
aggregates again, with the formulas of the flagship's scripts/capacity.py and
its own percentile function, and fail when the result differs from what the series reported in the last
digit. This proves the numbers follow from the records. It cannot prove the
records are true; that is why the README says where each was measured, and
why CI measures the CPU row itself with the same load generator every day.

Checked for each level: the number of calls, of failed calls, calls a minute,
p50, p95, output tokens a second and the mean prompt; and that the records
are whole: a start, one level record per level in the order asked for, the
calls that level counted and no others, an end.
"""
import calendar
import contextlib
import glob
import hashlib
import json
import os
import re
import statistics
import sys
import time

# The percentile is capacity.py's own, from the release FLAGSHIP names: the
# nearest rank by Python's round(), which rounds halves to even. A library's
# percentile would pick another call for the p95 and differ in the last digit.
FLAGSHIP = os.environ.get("FLAGSHIP")
if not FLAGSHIP or not os.path.isfile(os.path.join(FLAGSHIP, "scripts", "capacity.py")):
    sys.exit("FLAGSHIP must name the unpacked flagship release (scripts/sources.sh path flagship)")
sys.path.insert(0, os.path.join(FLAGSHIP, "scripts"))
from capacity import pct  # noqa: E402


def levels_from(calls_path):
    """[(concurrency, wall_s, [call records])] from a CALLS.jsonl, or an error."""
    records = [json.loads(l) for l in open(calls_path, encoding="utf-8") if l.strip()]
    if not records or records[0].get("type") != "start":
        raise ValueError("the records do not begin with the series' start")
    asked = records[0]["levels"]
    pending, out, ended = [], [], False
    for r in records[1:]:
        if ended:
            raise ValueError("records follow the series' end")
        if r["type"] == "end":
            ended = True
        elif r["type"] == "call":
            if r["level"] is not None:
                pending.append(r)
        elif r["type"] == "level":
            c = r["concurrency"]
            mine = [p for p in pending if p["level"] == c]
            if len(mine) != len(pending):
                raise ValueError("calls of another level are recorded inside level %d" % c)
            if len(mine) != r["calls"]:
                raise ValueError("level %d counted %d calls and %d are recorded" % (c, r["calls"], len(mine)))
            out.append((c, r["wall_s"], mine))
            pending = []
        else:
            raise ValueError("a record of unknown type %r" % r.get("type"))
    if not ended:
        raise ValueError("the records do not end: the series stopped before it finished")
    if pending:
        raise ValueError("%d timed calls are recorded after the last level" % len(pending))
    if [c for c, _, _ in out] != asked:
        raise ValueError("levels recorded %s, asked for %s" % ([c for c, _, _ in out], asked))
    return out


def aggregate(c, wall, done):
    """One level as capacity.py reports it, from its calls."""
    n = len(done)
    ok = [d for d in done if d["ok"]]
    lat = [d["s"] for d in ok]
    return {"concurrency": c, "calls": n, "failed": n - len(ok), "wall_s": round(wall, 1),
            "calls_per_min": round(len(ok) / wall * 60, 1) if wall else None,
            "p50_s": round(statistics.median(lat), 2) if lat else None,
            "p95_s": round(pct(lat, 0.95), 2) if lat else None,
            "out_tokens_per_s": round(sum(d["completion"] or 0 for d in ok) / wall, 1) if wall else None,
            "prompt_tokens_mean": round(statistics.mean(d["prompt"] for d in ok if d["prompt"]), 0)
            if any(d["prompt"] for d in ok) else None}


def check(out_path, calls_path):
    reported = json.load(open(out_path, encoding="utf-8"))
    try:
        levels = levels_from(calls_path)
    except (ValueError, KeyError) as e:
        print("FAIL  the call records of %s are not whole: %s" % (os.path.basename(calls_path), e))
        return 1
    if len(levels) != len(reported["levels"]):
        print("FAIL  %d levels reported, %d recorded" % (len(reported["levels"]), len(levels)))
        return 1
    bad = 0
    for (c, wall, done), rep in zip(levels, reported["levels"]):
        again = aggregate(c, wall, done)
        diff = {k: (rep.get(k), v) for k, v in again.items() if rep.get(k) != v}
        if diff:
            bad += 1
            print("FAIL  concurrency %d: reported and recomputed differ: %s" % (
                c, ", ".join("%s %s vs %s" % (k, a, b) for k, (a, b) in sorted(diff.items()))))
        else:
            print("PASS  concurrency %d: %s calls a minute, p50 %s s, p95 %s s, %d of %d failed, recomputed from %d call records"
                  % (c, again["calls_per_min"], again["p50_s"], again["p95_s"], again["failed"], again["calls"], len(done)))
    return 1 if bad else 0


def table(directory):
    rows = []
    for out in sorted(glob.glob(os.path.join(directory, "**", "capacity.json"), recursive=True)):
        calls = os.path.join(os.path.dirname(out), "calls.jsonl")
        r = json.load(open(out, encoding="utf-8"))
        if check(out, calls) != 0:
            sys.exit("%s does not follow from its call records" % out)
        s = r["server"]
        for lv in r["levels"]:
            rows.append((s["MODEL"], s.get("ACCELERATOR") or "CPU", int(s["SLOTS"]), int(s["THREADS"]), lv))
    rows.sort(key=lambda x: (x[0], x[1], x[2], x[4]["concurrency"]))
    print("| Model | On | Slots x threads | Concurrency | Calls a minute | p50 | p95 | Output tokens/s | Failed |")
    print("|---|---|---|---|---|---|---|---|---|")
    for model, on, slots, threads, lv in rows:
        print("| %s | %s | %d x %d | %d | %s | %s s | %s s | %s | %d of %d |" % (
            model, on, slots, threads, lv["concurrency"], lv["calls_per_min"], lv["p50_s"], lv["p95_s"],
            lv["out_tokens_per_s"], lv["failed"], lv["calls"]))


def whole(unit):
    """A unit's files are the ones its SHA256SUMS lists, each with its hash;
    only the runner's done marker, written after, stands outside it."""
    listed = {}
    with open(os.path.join(unit, "SHA256SUMS"), encoding="utf-8") as f:
        for line in f:
            h, n = line.rstrip("\n").split("  ", 1)
            listed[n] = h
    have = {n for n in os.listdir(unit) if n not in ("SHA256SUMS", "done")}
    if set(listed) != have:
        return "files %s are not the ones its SHA256SUMS lists" % sorted(have ^ set(listed))
    for n, h in listed.items():
        with open(os.path.join(unit, n), "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != h:
                return "%s is not the file its SHA256SUMS hashes" % n
    return None


def series_set(directory):
    """Line 1's table (ADR 1): every unit of every series under DIR, whole and
    recomputed from its calls, and for each unit and concurrency the median
    of the series' calls a minute with their lowest and highest, the median
    p95, and the failed calls of all of them. A unit missing from a series
    fails it: a set is the same plan measured on different days."""
    names = sorted(d for d in os.listdir(directory) if os.path.isdir(os.path.join(directory, d, "units")))
    units = {n: sorted(os.listdir(os.path.join(directory, n, "units"))) for n in names}
    if len(names) < 2 or any(units[n] != units[names[0]] for n in names):
        sys.exit("the series under %s do not hold the same units: %s" % (directory, units))
    rows = []
    for u in units[names[0]]:
        per = []
        for n in names:
            d = os.path.join(directory, n, "units", u)
            bad = whole(d)
            if bad:
                sys.exit("%s/%s: %s" % (n, u, bad))
            with contextlib.redirect_stdout(sys.stderr):  # the table alone goes to stdout
                ok = check(os.path.join(d, "capacity.json"), os.path.join(d, "calls.jsonl")) == 0
            if not ok:
                sys.exit("%s/%s does not follow from its call records" % (n, u))
            m = json.load(open(os.path.join(d, "manifest.json"), encoding="utf-8"))["unit"]
            per.append((m, json.load(open(os.path.join(d, "capacity.json"), encoding="utf-8"))["levels"]))
        m = per[0][0]
        if any(x[0] != m for x in per):
            sys.exit("%s is not the same unit in every series" % u)
        for i, lv in enumerate(per[0][1]):
            got = [x[1][i] for x in per]
            if any(g["concurrency"] != lv["concurrency"] for g in got):
                sys.exit("%s: the series' levels differ" % u)
            cpm = [g["calls_per_min"] for g in got]
            rows.append((m["model"], m["power_limit_w"], m["server_cpus"], lv["concurrency"], statistics.median(cpm),
                         min(cpm), max(cpm), statistics.median(g["p95_s"] for g in got),
                         sum(g["failed"] for g in got), sum(g["calls"] for g in got)))
    print("Measured on a workstation with an RTX 4090, series %s, each recomputed from its call records." % ", ".join(names))
    print()
    print("| Model | Power limit | Server CPUs | Concurrency | Calls a minute, median (lowest-highest) | p95, median | Failed |")
    print("|---|---|---|---|---|---|---|")
    for model, w, cpus, c, med, lo, hi, p95, failed, calls in rows:
        print("| %s | %d W | %s | %d | %.1f (%.1f-%.1f) | %.2f s | %d of %d |" % (
            model, w, cpus, c, med, lo, hi, p95, failed, calls))


# Server arguments that keep part of the model on the CPU: the card's board
# power then leaves out the CPU's share, and no energy per token follows.
CPU_LAYERS = {"--n-cpu-moe", "--cpu-moe", "-ot", "--override-tensor"}
# A power figure needs this many readings inside its window. A Mac's reading
# changes once a minute, so a 30-second level holds one at most: its figure
# would be the level before's.
MIN_READINGS = 3
TIMING = re.compile(r"prompt eval time =\s*([0-9.]+) ms /\s*([0-9]+) tokens")
STATION_TIME = "%Y/%m/%d %H:%M:%S"


def prompt_rate(server_log, min_tokens=100):
    """The median prompt tokens a second the server timed, from its own
    print_timing lines, over prompts of min_tokens or more: a prompt the cache
    already holds is evaluated in a token or two and says nothing of the rate."""
    with open(server_log, encoding="utf-8", errors="replace") as f:
        rates = [int(n) / (float(ms) / 1000) for ms, n in TIMING.findall(f.read())
                 if int(n) >= min_tokens and float(ms) > 0]
    return round(statistics.median(rates), 1) if rates else None


def utc_seconds(stamp):
    """A sample's time, as either runner writes it, in seconds since 1970 UTC:
    the Mac's 2026-12-04T03:08:11Z, the station's nvidia-smi 2026/12/02
    17:05:08.573 (its guest keeps UTC)."""
    stamp = stamp.strip()
    if stamp.endswith("Z"):
        return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))
    whole, _, frac = stamp.partition(".")
    return calendar.timegm(time.strptime(whole, STATION_TIME)) + (float("0." + frac) if frac else 0.0)


def samples(path):
    """[(seconds, {power_w, input_w, battery_w, memory_bytes})] from a unit's
    gpu-samples.csv. On the station power_w is the card's board power from
    nvidia-smi and memory its memory in use. On a Mac input_w is the whole
    machine at the adapter, battery_w the battery's power (below zero while
    it gives power), power_w their difference, the machine's draw, only where
    the battery was read, and memory the GPU's memory in use.

    "fresh" says whether the sample carries a new reading. nvidia-smi reads
    the card every sample. A Mac's input and battery readings change once a
    minute while the runner samples twice a second, so a Mac's sample is
    fresh only where its input or battery reading differs from the sample
    before; the first sample of a unit is not, since it may have been read
    before the unit began."""
    out, prev = [], None
    with open(path, encoding="utf-8") as f:
        head = [h.strip() for h in f.readline().split(",")]
        for line in f:
            cells = [c.strip() for c in line.split(",")]
            if len(cells) != len(head):
                continue
            row = dict(zip(head, cells))
            num = lambda k: float(row[k]) if row.get(k) not in (None, "", "[N/A]") else None  # noqa: E731
            if "power.draw [W]" in row:
                mem = num("memory.used [MiB]")
                v = {"power_w": num("power.draw [W]"), "input_w": None, "battery_w": None,
                     "memory_bytes": mem * 1048576 if mem is not None else None, "fresh": True}
                t = row["timestamp"]
            else:
                inp, bat = num("system_power_in_mw"), num("battery_power_mw")
                v = {"input_w": inp / 1000 if inp is not None else None,
                     "battery_w": bat / 1000 if bat is not None else None,
                     "memory_bytes": num("gpu_memory_in_use_bytes")}
                v["power_w"] = v["input_w"] - v["battery_w"] if inp is not None and bat is not None else None
                v["fresh"] = prev is not None and (inp, bat) != prev
                prev = (inp, bat)
                t = row["t"]
            out.append((utc_seconds(t), v))
    return out


def median_of(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def unit_figures(unit):
    """One unit's figures for the comparison, every one from its records:
    output tokens a second one call at a time and at its highest concurrency,
    calls a minute and p95 there, the server's prompt rate, the peak memory,
    and the median power while its highest concurrency ran, with the energy
    per million output tokens that follows."""
    bad = whole(unit)
    if bad:
        sys.exit("%s: %s" % (unit, bad))
    levels = levels_from(os.path.join(unit, "calls.jsonl"))
    agg = {c: aggregate(c, wall, done) for c, wall, done in levels}
    top = max(agg)
    done = next(d for c, _, d in levels if c == top)
    lo, hi = min(d["start_unix"] for d in done), max(d["start_unix"] + d["s"] for d in done)
    rows = samples(os.path.join(unit, "gpu-samples.csv"))
    # Only readings taken inside the window, and enough of them: a Mac's
    # reading that changed before the window belongs to the level before.
    inside = [v for t, v in rows if lo <= t <= hi and v["fresh"]]
    if len(inside) < MIN_READINGS:
        inside = []
    power = median_of(v["power_w"] for v in inside)
    out = agg[top]["out_tokens_per_s"]
    args = json.load(open(os.path.join(unit, "manifest.json"), encoding="utf-8")).get("server_args") or []
    on_cpu = any(a in CPU_LAYERS for a in args)
    return {"one_out": agg[min(agg)]["out_tokens_per_s"], "top": top, "top_out": out,
            "top_cpm": agg[top]["calls_per_min"], "top_p95": agg[top]["p95_s"],
            "failed": sum(a["failed"] for a in agg.values()), "calls": sum(a["calls"] for a in agg.values()),
            "prompt": prompt_rate(os.path.join(unit, "server.log")),
            "memory": max((v["memory_bytes"] for _, v in rows if v["memory_bytes"] is not None), default=None),
            "power": power, "input": median_of(v["input_w"] for v in inside),
            "mac": any(v["input_w"] is not None for _, v in rows),
            "on_cpu": on_cpu, "samples": len(inside),
            "wh_per_m": power / out * 1e6 / 3600 if power and out and not on_cpu else None}


def compare(series_dirs):
    """Machines side by side: every unit of every series named, grouped by
    machine and model, with the median of the series and its lowest and
    highest for the speeds. The power column says which power it is: a card's
    board power is not a machine at the wall, and a Mac's adapter input plus
    its battery is an estimate of the machine, not a reading at the wall.
    Under the table, how long each machine held a level, and how far one
    model's series spread at the top concurrency: levels of different length
    are not one measurement, and the line says so when they differ."""
    groups = {}
    held = {}
    for s in series_dirs:
        for u in sorted(os.listdir(os.path.join(s, "units"))):
            d = os.path.join(s, "units", u)
            if not os.path.isfile(os.path.join(d, "done")):
                continue
            with contextlib.redirect_stdout(sys.stderr):
                if check(os.path.join(d, "capacity.json"), os.path.join(d, "calls.jsonl")) != 0:
                    sys.exit("%s does not follow from its call records" % d)
            capacity = json.load(open(os.path.join(d, "capacity.json"), encoding="utf-8"))
            server = capacity["server"]
            machine = server.get("ACCELERATOR") or "CPU"
            held.setdefault(machine, set()).add(capacity.get("min_seconds"))
            groups.setdefault((machine, server["MODEL"]), []).append(
                (os.path.basename(s), unit_figures(d)))

    def spread(xs, fmt):
        xs = [x for x in xs if x is not None]
        if not xs:
            return "not measured"
        if len(xs) == 1:
            return fmt % xs[0]
        return (fmt + " (" + fmt + "-" + fmt + ")") % (statistics.median(xs), min(xs), max(xs))

    print("Series %s, each unit whole and recomputed from its call records; speeds are the median of the series "
          "with the lowest and highest in brackets." % ", ".join(os.path.basename(s.rstrip("/")) for s in series_dirs))
    print()
    print("| Machine | Model | Series | Output tokens/s, one call | Output tokens/s at the top concurrency "
          "| Calls a minute there | p95 there | Prompt tokens/s (server) | Peak memory | Power there | Power read "
          "| Wh per 1M output tokens | Failed |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for (machine, model), runs in sorted(groups.items()):
        f = [x for _, x in runs]
        mac = any(x["mac"] for x in f)
        powered = [x for x in f if x["power"] is not None]
        kind = ("Mac adapter input + battery, an estimate (%d of %d series give %d readings or more of both "
                "inside the window; a Mac's reading changes once a minute)" % (len(powered), len(f), MIN_READINGS)
                if mac else "the card's board power (nvidia-smi), not the wall")
        unread = "not shown: fewer than %d readings inside the window" % MIN_READINGS
        mem = max((x["memory"] for x in f if x["memory"] is not None), default=None)
        print("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %d of %d |" % (
            machine, model, ", ".join(n for n, _ in runs), spread([x["one_out"] for x in f], "%.1f"),
            spread([x["top_out"] for x in f], "%.1f") + " at %d" % f[0]["top"],
            spread([x["top_cpm"] for x in f], "%.1f"), spread([x["top_p95"] for x in f], "%.2f s"),
            spread([x["prompt"] for x in f], "%.0f"),
            "%.1f GB" % (mem / 1e9) if mem else "not measured",
            spread([x["power"] for x in powered], "%.0f W") if powered else unread, kind,
            "not shown: part of the model runs on the CPU, which the board power leaves out"
            if any(x["on_cpu"] for x in f) else spread([x["wh_per_m"] for x in powered], "%.0f") if powered else unread,
            sum(x["failed"] for x in f), sum(x["calls"] for x in f)))

    def seconds(machine):
        xs = sorted(held[machine], key=lambda x: (x is None, x))
        return " or ".join("not recorded" if x is None else "%g s" % x for x in xs)

    def widest(machine):
        worst = None
        for (m, model), runs in groups.items():
            xs = [x["top_cpm"] for _, x in runs if x["top_cpm"] is not None]
            if m == machine and len(xs) > 1 and statistics.median(xs):
                gap = (max(xs) - min(xs)) / statistics.median(xs) * 100
                if worst is None or gap > worst[0]:
                    worst = (gap, model)
        return "" if worst is None else " (the series of %s differ by up to %.0f %% of their median calls a minute " \
            "at the top concurrency)" % (worst[1], worst[0])

    machines = sorted(held)
    same = len({frozenset(held[m]) for m in machines}) == 1
    print()
    print("Each level was held for at least: %s. %s" % (
        "; ".join("%s: %s%s" % (m, seconds(m), widest(m)) for m in machines),
        "The machines held their levels equally long." if same else
        "The machines held their levels for different lengths of time, so their rows are not one measurement."))


def units(series_dirs):
    """One line of the station: one plan measured as several series, each
    unit a row with the median of the series and its lowest and highest.
    Every series must hold the same units, each done, whole and recomputed
    from its calls. A card's memory in use counts every process on it, and
    what else ran changed from one series to the next, so the row gives what
    each series' server added: its peak less the first reading, taken before
    the server started. Under the table, how long a level was held and how far one
    unit's series spread at the top concurrency, so that a difference smaller
    than that is not read as one."""
    names = [os.path.basename(s.rstrip("/")) for s in series_dirs]
    held = {n: sorted(os.listdir(os.path.join(s, "units"))) for n, s in zip(names, series_dirs)}
    if len(names) < 2 or any(held[n] != held[names[0]] for n in names):
        sys.exit("the series named do not hold the same units: %s" % held)
    seconds, rows = set(), []
    for u in held[names[0]]:
        runs, unit = [], None
        for s in series_dirs:
            d = os.path.join(s, "units", u)
            if not os.path.isfile(os.path.join(d, "done")):
                sys.exit("%s is not done" % d)
            with contextlib.redirect_stdout(sys.stderr):
                if check(os.path.join(d, "capacity.json"), os.path.join(d, "calls.jsonl")) != 0:
                    sys.exit("%s does not follow from its call records" % d)
            m = json.load(open(os.path.join(d, "manifest.json"), encoding="utf-8"))["unit"]
            if unit is not None and m != unit:
                sys.exit("%s is not the same unit in every series" % u)
            unit = m
            seconds.add(json.load(open(os.path.join(d, "capacity.json"), encoding="utf-8")).get("min_seconds"))
            f = unit_figures(d)
            first = samples(os.path.join(d, "gpu-samples.csv"))
            before = first[0][1]["memory_bytes"] if first else None
            f["added"] = f["memory"] - before if f["memory"] is not None and before is not None else None
            runs.append(f)
        rows.append((u, unit, runs))

    def spread(xs, fmt):
        xs = [x for x in xs if x is not None]
        if not xs:
            return "not measured"
        if len(xs) == 1:
            return fmt % xs[0]
        return (fmt + " (" + fmt + "-" + fmt + ")") % (statistics.median(xs), min(xs), max(xs))

    unread = "not shown: fewer than %d readings inside the window" % MIN_READINGS
    print("Measured on a workstation with an RTX 4090, series %s, each unit whole and recomputed from its call "
          "records; figures are the median of the series with the lowest and highest in brackets." % ", ".join(names))
    print()
    print("| Model | Power limit | Output tokens/s, one call | Output tokens/s at the top concurrency "
          "| Calls a minute there | p95 there | Card memory the server added "
          "| Board power there | Wh per 1M output tokens | Failed |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    worst = None
    for u, m, f in rows:
        cpm = [x["top_cpm"] for x in f]
        mid = statistics.median(cpm)
        if mid and (worst is None or (max(cpm) - min(cpm)) / mid * 100 > worst[0]):
            worst = ((max(cpm) - min(cpm)) / mid * 100, u)
        powered = [x for x in f if x["power"] is not None]
        print("| %s | %d W | %s | %s at %d | %s | %s | %s | %s | %s | %d of %d |" % (
            m["model"], m["power_limit_w"], spread([x["one_out"] for x in f], "%.1f"),
            spread([x["top_out"] for x in f], "%.1f"), f[0]["top"], spread(cpm, "%.1f"),
            spread([x["top_p95"] for x in f], "%.2f s"),
            spread([x["added"] / 1e9 if x["added"] is not None else None for x in f], "%.1f GB"),
            spread([x["power"] for x in powered], "%.0f W") if powered else unread,
            "not shown: part of the model runs on the CPU, which the board power leaves out"
            if any(x["on_cpu"] for x in f) else spread([x["wh_per_m"] for x in powered], "%.0f") if powered else unread,
            sum(x["failed"] for x in f), sum(x["calls"] for x in f)))
    held_for = " or ".join("not recorded" if x is None else "%g s" % x
                           for x in sorted(seconds, key=lambda x: (x is None, x)))
    print()
    print("Each level was held for at least %s. At the top concurrency one unit's series differ by up to %.0f %% "
          "of their median calls a minute (%s). Power is the card's board power read by nvidia-smi, not the "
          "machine at the wall." % (held_for, worst[0] if worst else 0, worst[1] if worst else "none"))


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "units":
        units(sys.argv[2:])
        sys.exit(0)
    if len(sys.argv) >= 3 and sys.argv[1] == "compare":
        compare(sys.argv[2:])
        sys.exit(0)
    if len(sys.argv) == 4 and sys.argv[1] == "check":
        sys.exit(check(sys.argv[2], sys.argv[3]))
    if len(sys.argv) == 3 and sys.argv[1] == "table":
        table(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == "set":
        series_set(sys.argv[2])
        sys.exit(0)
    sys.exit(__doc__)
