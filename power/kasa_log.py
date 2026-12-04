#!/usr/bin/env python3
"""power/kasa_log.py OUT - read one Kasa plug's power about once a second,
read only, and write it to one CSV file per UTC day under OUT.

It is the wall-power reading for a cost per token: the plug sits between the
UPS and one machine, and nothing else is on it. A unit's watt-hours are its
readings integrated from its manifest's started to its ended time.

    KASA_HOST         the plug's address on the local network
    KASA_LABEL        a short name for the files (lowercase letters, digits, -)
    KASA_CREDENTIALS  a file with KASA_USERNAME= and KASA_PASSWORD= lines, the
                      TP-Link account the plug is bound to; by default
                      $CREDENTIALS_DIRECTORY/kasa (systemd LoadCredential)

What it writes:
  - OUT/LABEL-YYYY-MM-DD.csv, the date in UTC, one row a reading:
    t (UTC, milliseconds), power_w, voltage_v, current_a, energy_total_kwh
    (the plug's own counter, as a cross-check) and read_ms (how long the
    reading took). A value the plug does not give is left empty.
  - OUT/LABEL.last-ok, the UTC time of the last good reading, replaced
    whole each time: a watcher that finds it older than two minutes raises
    an alarm.

Read only. The plug is reached through python-kasa over the local network
(KLAP over HTTP, port 80; the account is used for the handshake, nothing is
sent to the cloud), and the only calls made on it are the connection, an
update and a disconnection. Nothing here switches it, sets a schedule or a
timer, or changes a setting: on the workstation that would be a hard power
cut. tests/kasa_log.sh holds this file to that.

A failed reading writes no row and leaves last-ok as it was; the error is
logged by its class name only, never its text, which could carry the
account. The connection is then made again, after 5 s, doubling to 60 s.
"""
import asyncio
import os
import re
import sys
import time

HEADER = "t,power_w,voltage_v,current_a,energy_total_kwh,read_ms\n"
ENERGY = "Energy"  # python-kasa's Module.Energy


def credentials(path):
    """The account's name and password from the file, never printed."""
    vals = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            key, sep, value = line.rstrip("\r\n").partition("=")
            if sep:
                vals[key.strip()] = value
    user, password = vals.get("KASA_USERNAME", ""), vals.get("KASA_PASSWORD", "")
    if not user or not password:
        raise SystemExit("%s has no KASA_USERNAME line or no KASA_PASSWORD line" % path)
    return user, password


def stamp(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % int((t % 1) * 1000)


def value(v):
    return "" if v is None else repr(round(float(v), 4))


async def read_once(dev, clock):
    """One reading: (time it began, [power, voltage, current, total], ms)."""
    t0 = clock()
    await dev.update()
    e = dev.modules[ENERGY]
    return t0, [e.current_consumption, e.voltage, e.current, e.consumption_total], round((clock() - t0) * 1000)


class Writer:
    """The day's file, opened per row so a new UTC day starts a new file."""

    def __init__(self, out, label):
        self.out, self.label = out, label

    def row(self, t, values, ms):
        path = os.path.join(self.out, "%s-%s.csv" % (self.label, time.strftime("%Y-%m-%d", time.gmtime(t))))
        new = not os.path.exists(path)
        with open(path, "a", encoding="utf-8") as f:
            if new:
                f.write(HEADER)
            f.write(",".join([stamp(t)] + [value(v) for v in values] + [str(ms)]) + "\n")

    def ok(self, t):
        path = os.path.join(self.out, self.label + ".last-ok")
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(stamp(t) + "\n")
        os.replace(path + ".tmp", path)


async def run(connect, writer, clock, sleep, log, period=1.0, count=None):
    """Read every period seconds, count times or for ever."""
    dev, backoff, n = None, 5, 0
    while count is None or n < count:
        n += 1
        start = clock()
        try:
            if dev is None:
                dev = await connect()
            t, values, ms = await read_once(dev, clock)
            writer.row(t, values, ms)
            writer.ok(t)
            backoff = 5
        except Exception as e:  # any failure: no row, no last-ok, connect again
            log("reading failed (%s); connecting again in %d s" % (type(e).__name__, backoff))
            if dev is not None:
                try:
                    await dev.disconnect()
                except Exception:
                    pass
                dev = None
            await sleep(backoff)
            backoff = min(backoff * 2, 60)
            continue
        await sleep(max(0.0, period - (clock() - start)))


def log(text):
    print("%s %s" % (stamp(time.time()), text), file=sys.stderr, flush=True)


def main(argv):
    if len(argv) != 1:
        sys.exit(__doc__)
    out = argv[0]
    host = os.environ.get("KASA_HOST", "")
    label = os.environ.get("KASA_LABEL", "")
    if not host or not re.fullmatch(r"[a-z0-9-]{1,32}", label):
        sys.exit("KASA_HOST and KASA_LABEL (lowercase letters, digits, -) are needed")
    path = os.environ.get("KASA_CREDENTIALS") or os.path.join(os.environ.get("CREDENTIALS_DIRECTORY", ""), "kasa")
    user, password = credentials(path)
    os.makedirs(out, exist_ok=True)
    from kasa import Credentials, Discover  # only on the logger's host

    async def connect():
        # Every connection type tried over TCP, with no UDP discovery.
        dev = await Discover.try_connect_all(host, credentials=Credentials(user, password))
        if dev is None:
            raise ConnectionError("no connection type answered")
        if ENERGY not in dev.modules:
            raise LookupError("the plug gives no energy readings")
        return dev

    log("reading %s into %s as %s" % (host, out, label))
    asyncio.run(run(connect, Writer(out, label), time.time, asyncio.sleep, log))


if __name__ == "__main__":
    main(sys.argv[1:])
