#!/usr/bin/env python3
"""power/shelly_log.py - read one Shelly plug's power, read only.

    shelly_log.py --pair FILE...
        once, by hand, at a terminal. Each FILE holds {"host": "ADDRESS"}
        already; ask for its plug's password, which is not shown, read the
        plug once and complete FILE
    shelly_log.py --read FILE LABEL OUT
        read the plug every five seconds into one CSV file per UTC day
    shelly_log.py --energy OUT LABEL START END OFFSET [TO]
        the energy between two UTC times by the plug's own counter, for one
        model under one load (ADR 14). START and
        END are by the clock of the machine the series ran on, and OFFSET is
        how many seconds that clock is ahead of this one's (below zero:
        behind). With TO, a directory, also write the series' own rows and
        the result there, as wall-LABEL.csv and wall-LABEL.json

It is the wall-power reading for a cost per token: the plug sits in front of
one machine, and nothing else is on it. The plug behind a UPS counts what the
machine takes and none of the UPS's own loss.

Read only. Two methods are ever sent, Switch.GetStatus and
Shelly.GetDeviceInfo, both as GET. path_of refuses any other before a
connection is opened: on a machine with no battery, a switch or a restart of
the plug would be a hard power cut. tests/shelly_log.sh holds this file to
that.

The plug asks for a digest (RFC 7616, SHA-256), so the password is never sent.
FILE does not hold it either: it holds the plug's address, its device id and
the digest's first hash. That hash opens this one plug, to switch it off as
much as to read it, so FILE is kept like a password: it is its user's alone,
and is not read when anyone else can. A plug that calls itself by another id
than FILE's is given no digest and is not read. That catches a wrong address,
not an impostor: the id is no secret, and the plug proves nothing before it is
answered. Whoever poses as the plug, or hears the network, holds one digest to
guess the password from. It is good for that one reading and switches nothing,
and only a long random password keeps the guess out of reach; --pair takes
none shorter than SHORTEST characters.

What --read writes:
  - OUT/LABEL-YYYY-MM-DD.csv, the date in UTC, one row a reading: t (UTC,
    milliseconds), plug (LABEL), power_w, voltage_v, current_a,
    energy_total_wh (the plug's own counter), fw (its firmware) and read_ms.
    The firmware is asked for again with every new digest, once an hour at
    the longest;
  - OUT/LABEL.last-ok, the UTC time of the last good reading.
A failed reading writes no row and leaves last-ok as it was. An error is
logged by its class name only: its text could carry the address. No address,
id or hash is ever printed or written anywhere but to FILE. A day's file may
be compressed once its day is over (.csv.gz); --energy reads it so.
"""
import csv
import getpass
import gzip
import hashlib
import http.client
import json
import math
import os
import re
import stat
import statistics
import sys
import time
import warnings
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kasa_log as kl  # noqa: E402  the files, the clock and the address, as the other plug's logger has them

READS = ("Switch.GetStatus", "Shelly.GetDeviceInfo")
HEADER = "t,plug,power_w,voltage_v,current_a,energy_total_wh,fw,read_ms\n"
LABEL = re.compile(r"[a-z0-9-]{1,32}")
HASH = re.compile(r"[0-9a-f]{64}")
FIRMWARE = re.compile(r"[0-9A-Za-z.-]{1,40}")
PERIOD, TIMEOUT = 5.0, 5
# A digest's nonce is good for an hour; a new one is asked for before that.
NONCE_S = 3000
# One digest is enough to try passwords against, so a short one is not taken.
SHORTEST = 12
# --energy: a reading this near each end, and no gap between two longer than
# this, or the counter's ends are not the series'.
NEAR_S, GAP_S = 15, 60
# The counter and the sum of the powers may be this far apart, as a share of
# the counter's figure (ADR 14).
MOST_APART = 0.03
# So a window holds at least this many of the counter's own steps.
LEAST_STEPS = 34
# Two clocks further apart than this are not set, and their times say nothing.
MOST_OFFSET_S = 60


def sha(text):
    """SHA-256 because the plug's digest is made of it (RFC 7616): a slower
    hash, right for a password that is only kept, would open no plug."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def path_of(method):
    """The request for a method that only reads; any other is refused here,
    before anything is sent."""
    if method not in READS:
        raise PermissionError("not a method that only reads")
    return "/rpc/" + method + ("?id=0" if method == "Switch.GetStatus" else "")


def challenge(header):
    """The fields of the plug's WWW-Authenticate line."""
    if not (header or "").lower().startswith("digest "):
        raise ValueError("no digest asked for")
    got = {k.lower(): v for k, v in re.findall(r'(\w+)\s*=\s*"?([^",]+)"?', header[7:])}
    if got.get("algorithm", "").upper() != "SHA-256" or "auth" not in got.get("qop", "").split() or not got.get("nonce"):
        raise ValueError("a digest of another kind")
    return got


class Plug:
    """One plug, read over plain HTTP: no proxy, no redirect, one connection a
    request. hash1 is the digest's first hash; ident the id it must have."""

    def __init__(self, host, ident, hash1, clock=time.monotonic, connection=http.client.HTTPConnection):
        self.host, self.ident, self.hash1 = host, ident, hash1
        self.clock, self.connection = clock, connection
        self.nonce, self.since, self.count, self.fw = None, 0.0, 0, ""

    def _get(self, method, headers):
        """The one place that sends anything, and only what path_of lets by."""
        path = path_of(method)
        c = self.connection(self.host, 80, timeout=TIMEOUT)
        try:
            c.request("GET", path, headers=headers)
            r = c.getresponse()
            return r.status, r.getheader("WWW-Authenticate"), r.read(65536)
        finally:
            c.close()

    def _digest(self, method):
        path = path_of(method)
        self.count += 1
        nc, cnonce = "%08x" % self.count, os.urandom(12).hex()
        response = sha(":".join((self.hash1, self.nonce, nc, cnonce, "auth", sha("GET:" + path))))
        return {"Authorization": 'Digest username="admin", realm="%s", nonce="%s", uri="%s", algorithm=SHA-256, qop=auth, nc=%s, cnonce="%s", response="%s"'
                % (self.ident, self.nonce, path, nc, cnonce, response)}

    def info(self):
        """The plug's id and firmware, which it gives without a digest."""
        status, _, body = self._get("Shelly.GetDeviceInfo", {})
        if status != 200:
            raise ConnectionError("no device info")
        said = json.loads(body)
        if not isinstance(said.get("id"), str) or not FIRMWARE.fullmatch(str(said.get("ver", ""))):
            raise ValueError("no id or no firmware")
        return said["id"], said["ver"]

    def begin(self, method):
        """A new nonce, from the pinned plug only, and its firmware with it."""
        self.nonce = None
        ident, fw = self.info()
        if ident != self.ident:
            raise LookupError("not the pinned plug")
        status, asked, _ = self._get(method, {})
        if status != 401:
            raise PermissionError("the plug is open to anyone, or did not ask for a digest")
        got = challenge(asked)
        if got.get("realm") != self.ident:
            raise LookupError("not the pinned plug")
        self.nonce, self.since, self.count, self.fw = got["nonce"], self.clock(), 0, fw

    def status(self):
        """[watts, volts, amperes, watt-hours counted in all]."""
        method = "Switch.GetStatus"
        if self.nonce is None or self.clock() - self.since > NONCE_S:
            self.begin(method)
        code, _, body = self._get(method, self._digest(method))
        if code == 401:  # the plug let the nonce go, as after a restart
            self.begin(method)
            code, _, body = self._get(method, self._digest(method))
        if code != 200:
            self.nonce = None
            raise PermissionError("the plug refused the reading")
        said = json.loads(body)
        values = [said["apower"], said["voltage"], said["current"], said["aenergy"]["total"]]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
            raise ValueError("a reading that is not a number")
        return values


# --- the file of one plug ----------------------------------------------------

def host_of(text):
    try:
        return kl.checked_host(text)
    except SystemExit:
        raise SystemExit("the address must be the plug's private IPv4 address") from None


def read_closed(path):
    """What FILE holds: not through a link, of root or this user, closed to
    all others."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, encoding="utf-8") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid not in (0, os.geteuid()) or st.st_mode & 0o077:
            raise SystemExit("the plug's file must be a file of root or this user that no one else can read")
        return json.load(f)


def checked_file(said):
    if not isinstance(said, dict) or set(said) != {"host", "id", "hash1"} or not HASH.fullmatch(str(said["hash1"])) \
            or not isinstance(said["id"], str) or not said["id"] or not isinstance(said["host"], str):
        raise SystemExit("the plug's file is not one --pair wrote")
    host_of(said["host"])
    return said


def load_file(path):
    return checked_file(read_closed(path))


def address_in(path):
    """The address in a FILE that --pair has not completed yet."""
    said = read_closed(path)
    if not isinstance(said, dict) or set(said) != {"host"} or not isinstance(said["host"], str):
        raise SystemExit("%s: not a file with the plug's address alone; one that is complete is not asked for again" % os.path.basename(path))
    return host_of(said["host"])


def hidden(prompt):
    """A password typed with nothing shown, or none at all: getpass would
    otherwise fall back to a line that is shown."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt)


def pair(paths, ask_hidden=hidden, plug=Plug, say=print):
    """Ask for each plug's password, read the plug once and complete its file.
    Nothing asked for or found out is ever said back."""
    hosts = [address_in(path) for path in paths]
    for path, host in zip(paths, hosts):
        name = os.path.basename(path)
        try:
            ident, _ = plug(host, "", "").info()
            password = ask_hidden("%s: its password (not shown): " % name)
            if len(password) < SHORTEST:
                raise SystemExit("%s: left as it was, the password is shorter than %d characters: set a long random one on the plug" % (name, SHORTEST))
            hash1 = sha("admin:%s:%s" % (ident, password))
            plug(host, ident, hash1).status()
        except Exception as e:  # the class only: the text could carry the address
            raise SystemExit("%s: left as it was, the plug was not read (%s)" % (name, type(e).__name__)) from None
        with os.fdopen(os.open(path + ".new", kl.NOFOLLOW | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            json.dump({"host": host, "id": ident, "hash1": hash1}, f)
            f.write("\n")
        os.replace(path + ".new", path)
        say("%s: complete, and the plug was read once" % name)


# --- reading -----------------------------------------------------------------

class Writer(kl.Writer):
    """The other logger's files, with this one's rows."""

    def reading(self, t, values, fw, ms):
        path = os.path.join(self.out, "%s-%s.csv" % (self.label, time.strftime("%Y-%m-%d", time.gmtime(t))))
        with os.fdopen(os.open(path, kl.NOFOLLOW | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
            if os.fstat(f.fileno()).st_size == 0:
                f.write(HEADER)
            f.write(",".join([kl.stamp(t), self.label] + [kl.value(v) for v in values] + [fw, str(ms)]) + "\n")


def run(plug, writer, clock, sleep, log, count=None):
    """Read every PERIOD seconds, count times or for ever."""
    backoff, n = 5, 0
    while count is None or n < count:
        n += 1
        t = clock()
        try:
            values = plug.status()
            writer.reading(t, values, plug.fw, round((clock() - t) * 1000))
            writer.ok(t)
            backoff = 5
        except Exception as e:  # any failure: no row, no last-ok
            log("reading failed (%s); again in %d s" % (type(e).__name__, backoff))
            sleep(backoff)
            backoff = min(backoff * 2, 60)
            continue
        sleep(max(0.0, PERIOD - (clock() - t)))


# --- the energy of a series --------------------------------------------------

def when(text):
    for form in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ"):
        try:
            return datetime.strptime(text, form).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            pass
    raise SystemExit("%s is not a UTC time such as 2027-01-02T04:05:00Z" % text)


def lines_of(out, label, start, end):
    """The rows as written, from just before start to just after end, out of
    the files of those UTC days."""
    got = []
    for day in range(int((start - NEAR_S) // 86400), int((end + NEAR_S) // 86400) + 1):
        path = os.path.join(out, "%s-%s.csv" % (label, time.strftime("%Y-%m-%d", time.gmtime(day * 86400))))
        for name, opened in ((path, open), (path + ".gz", gzip.open)):
            if os.path.isfile(name):
                with opened(name, "rt", encoding="utf-8", newline="") as f:
                    got += list(csv.DictReader(f))
                break
    return [r for r in got if start - NEAR_S <= when(r["t"]) <= end + NEAR_S]


def rows_of(lines):
    """[(time, watts, watt-hours, firmware)]."""
    return [(when(r["t"]), float(r["power_w"]), float(r["energy_total_wh"]), r["fw"]) for r in lines]


def at(rows, t, k):
    """What column k of the rows was at t, the counter (2) or the power (1),
    on the line between the readings on either side."""
    before, after = [r for r in rows if r[0] <= t], [r for r in rows if r[0] >= t]
    if not before or not after:
        raise SystemExit("no reading within %d s on both sides of one end: no energy is given" % NEAR_S)
    a, b = before[-1], after[0]
    return a[k] if b[0] == a[0] else a[k] + (b[k] - a[k]) * (t - a[0]) / (b[0] - a[0])


def energy(rows, start, end):
    """What the plug counted from start to end, or why nothing is said."""
    if not end > start:
        raise SystemExit("the end is not after the start")
    wh = at(rows, end, 2) - at(rows, start, 2)
    pairs = list(zip(rows, rows[1:]))
    if any(b[2] < a[2] or b[0] <= a[0] for a, b in pairs):
        raise SystemExit("the counter or the clock went back: no energy is given")
    gap = max(b[0] - a[0] for a, b in pairs)
    if gap > GAP_S:
        raise SystemExit("no reading for %d s: no energy is given" % gap)
    moved = [b[0] for a, b in pairs if b[2] != a[2]]
    step = statistics.median([b - a for a, b in zip(moved, moved[1:])]) if len(moved) > 1 else math.inf
    if end - start < LEAST_STEPS * step:
        raise SystemExit("the window is shorter than %d steps of the counter: no energy is given" % LEAST_STEPS)
    # The power over the same window, its two ends found as the counter's are.
    power = [(start, at(rows, start, 1))] + [r[:2] for r in rows if start < r[0] < end] + [(end, at(rows, end, 1))]
    summed = sum((a[1] + b[1]) / 2 * (b[0] - a[0]) for a, b in zip(power, power[1:])) / 3600
    if abs(wh - summed) > MOST_APART * wh:
        raise SystemExit("the counter and the power are more than %d percent apart: no energy is given" % round(MOST_APART * 100))
    return {"wh": round(wh, 3), "mean_w": round(wh * 3600 / (end - start), 2), "seconds": round(end - start, 3),
            "wh_by_power": round(summed, 3), "counter_step_s": round(step, 1), "longest_gap_s": round(gap, 1), "fw": sorted({r[3] for r in rows})}


def of_series(out, label, start, end, offset, to=None):
    """The energy of a series whose START and END another machine's clock
    gave, OFFSET seconds ahead of this one's."""
    if not re.fullmatch(r"-?[0-9]{1,4}(\.[0-9]{1,3})?", offset) or abs(float(offset)) > MOST_OFFSET_S:
        raise SystemExit("OFFSET must be the seconds one clock is ahead of the other, at most %d" % MOST_OFFSET_S)
    a, b = when(start) - float(offset), when(end) - float(offset)
    lines = lines_of(out, label, a, b)
    said = dict(energy(rows_of(lines), a, b), plug=label, start=start, end=end, clock_offset_s=float(offset))
    text = json.dumps(said, indent=1, sort_keys=True) + "\n"
    if to is not None:
        rows = HEADER + "".join(",".join(r[k] for k in HEADER.strip().split(",")) + "\n" for r in lines)
        for name, what in (("csv", rows), ("json", text)):
            with os.fdopen(os.open(os.path.join(to, "wall-%s.%s" % (label, name)), kl.NOFOLLOW | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
                f.write(what)
    return text


def main(argv):
    if len(argv) >= 2 and argv[0] == "--pair":
        if not sys.stdin.isatty():
            sys.exit("--pair is run by hand, at a terminal")
        return pair(argv[1:])
    label = argv[2] if len(argv) >= 3 else ""
    if (argv[:1], len(argv)) not in ((["--read"], 4), (["--energy"], 6), (["--energy"], 7)):
        sys.exit(__doc__)
    if not LABEL.fullmatch(label):
        sys.exit("LABEL must be lowercase letters, digits and -")
    if argv[0] == "--energy":
        return print(of_series(argv[1], *argv[2:]), end="")
    said, out = load_file(argv[1]), kl.checked_out(argv[3])
    kl.log("reading the plug %s" % label)
    return run(Plug(said["host"], said["id"], said["hash1"]), Writer(out, label), time.time, time.sleep, kl.log)


if __name__ == "__main__":
    main(sys.argv[1:])
