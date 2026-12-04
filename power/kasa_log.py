#!/usr/bin/env python3
"""power/kasa_log.py OUT - read one Kasa plug's power about once a second,
read only, and write it to one CSV file per UTC day under OUT.
power/kasa_log.py --pin PIN - connect once, and write down how and to which
plug, for every later connection.

It is the wall-power reading for a cost per token: the plug sits between the
UPS and one machine, and nothing else is on it. A unit's watt-hours are its
readings integrated from its manifest's started to its ended time.

    KASA_HOST         the plug's address on the local network, an IPv4 address
    KASA_LABEL        a short name for the files (lowercase letters, digits, -)
    KASA_PIN          the file --pin wrote: the plug's connection type and its
                      device id
    KASA_CREDENTIALS  a file with KASA_USERNAME= and KASA_PASSWORD= lines, the
                      TP-Link account the plug is bound to; by default
                      $CREDENTIALS_DIRECTORY/kasa (systemd LoadCredential)

The plug is reached through python-kasa over the local network, over KLAP
only: the plug proves it knows the account before the logger proves
anything, so whatever else answers at that address learns nothing of the
account. --pin is run once, by hand: it tries the KLAP connection types in
turn and writes down the one that answered, with the plug's device id. The
pin file is read back only from a file no one else can write, and held
again to KLAP and an id. Every later connection uses that one type, and a
plug whose device id is not the pinned one is not read.

What it writes:
  - OUT/LABEL-YYYY-MM-DD.csv, the date in UTC, one row a reading:
    t (UTC, milliseconds), power_w, voltage_v, current_a, energy_total_kwh
    (the plug's own counter, as a cross-check) and read_ms (how long the
    reading took). A value the plug does not give is left empty.
  - OUT/LABEL.last-ok, the UTC time of the last good reading, replaced
    whole each time: a watcher that finds it older than two minutes raises
    an alarm.
OUT must be a directory of the user running it, not a link, that no group
or other user can write to, and no file in it is written through a link.

Read only. The only calls made on the plug are the connection, an update and
a disconnection. Nothing here switches it, sets a schedule or a timer, or
changes a setting: on the workstation that would be a hard power cut.
tests/kasa_log.sh holds this file to that.

A failed reading writes no row and leaves last-ok as it was; the error is
logged by its class name only, never its text, which could carry the
account. Only --pin, run by hand, prints a failed connection's text, with
the account's name and password cut out. The connection is then made again, after 5 s, doubling to 60 s.
"""
import asyncio
import ipaddress
import json
import os
import re
import stat
import sys
import time

HEADER = "t,power_w,voltage_v,current_a,energy_total_kwh,read_ms\n"
ENERGY = "Energy"  # python-kasa's Module.Energy
NOFOLLOW = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW
# The connection types --pin tries, every one KLAP: the plug proves it knows
# the account before the logger proves anything, so nothing else that answers
# at the address learns the account. No other type is ever tried.
KLAP_TYPES = [{"device_family": family, "encryption_type": "KLAP", "login_version": version, "https": False}
              for family in ("SMART.KASAPLUG", "SMART.TAPOPLUG") for version in (2, 1)]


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


def checked_host(host):
    """A private IPv4 address written plainly (ipaddress refuses leading
    zeros), never a name a resolver could answer, a loopback, a link-local or
    an unspecified one (a multicast one is not private)."""
    try:
        a = ipaddress.ip_address(host)
    except ValueError:
        a = None
    if a is None or a.version != 4 or not a.is_private or a.is_loopback or a.is_unspecified or a.is_link_local:
        raise SystemExit("KASA_HOST must be the plug's private IPv4 address")
    return host


def checked_out(out):
    """OUT made if missing, then held to: a directory, not a link, of this
    user, with no write for its group or others."""
    os.makedirs(out, mode=0o750, exist_ok=True)
    st = os.lstat(out)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o022:
        raise SystemExit("%s must be a directory of this user, not a link, that only it can write to" % out)
    return out


def checked_pin(pin):
    """A pin is a KLAP connection type and a device id, whether it was just
    made or read back from its file."""
    kind = pin.get("connection_type") if isinstance(pin, dict) else None
    if not isinstance(kind, dict) or str(kind.get("encryption_type", "")).upper() != "KLAP":
        raise SystemExit("the pin's connection type is not KLAP")
    if not isinstance(pin.get("device_id"), str) or not pin["device_id"]:
        raise SystemExit("the pin has no device id")
    return pin


def pin_of(dev):
    """What --pin writes: the connection type it reached the plug with, and
    the plug's device id."""
    return checked_pin({"connection_type": dev.config.connection_type.to_dict(), "device_id": dev.device_id})


def load_pin(path):
    """The pin file, not through a link, owned by root or this user, with
    no write for anyone else, and held again to what a pin is."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_uid not in (0, os.geteuid()) or st.st_mode & 0o022:
        os.close(fd)
        raise SystemExit("%s must be a file of root or this user that no one else can write" % path)
    with os.fdopen(fd, encoding="utf-8") as f:
        return checked_pin(json.load(f))


def redacted(text, *secrets):
    """text with every secret, and anything that holds one in any case, cut
    out: what --pin prints of an error, run by hand. The logger itself logs
    the class only."""
    for secret in sorted((x for x in secrets if x), key=len, reverse=True):
        text = re.sub(re.escape(secret), "<redacted>", text, flags=re.IGNORECASE)
    return text[:300]


def pin_failure(kind, e, user, password):
    """The line --pin prints for a type that did not answer: by hand, once,
    so the reason is shown, with the account cut out."""
    return "not %s %s (%s: %s)" % (kind["device_family"], kind["login_version"], type(e).__name__,
                                   redacted(str(e), user, password))


def same_plug(dev, pin):
    if dev.device_id != pin["device_id"]:
        raise LookupError("not the pinned plug")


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
    """The day's file, opened per row so a new UTC day starts a new file,
    never through a link."""

    def __init__(self, out, label):
        self.out, self.label = out, label

    def row(self, t, values, ms):
        path = os.path.join(self.out, "%s-%s.csv" % (self.label, time.strftime("%Y-%m-%d", time.gmtime(t))))
        with os.fdopen(os.open(path, NOFOLLOW | os.O_APPEND, 0o640), "a", encoding="utf-8") as f:
            if os.fstat(f.fileno()).st_size == 0:
                f.write(HEADER)
            f.write(",".join([stamp(t)] + [value(v) for v in values] + [str(ms)]) + "\n")

    def ok(self, t):
        path = os.path.join(self.out, self.label + ".last-ok")
        with os.fdopen(os.open(path + ".tmp", NOFOLLOW | os.O_TRUNC, 0o640), "w", encoding="utf-8") as f:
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
    pinning = len(argv) == 2 and argv[0] == "--pin"
    if not pinning and len(argv) != 1:
        sys.exit(__doc__)
    host = checked_host(os.environ.get("KASA_HOST", ""))
    path = os.environ.get("KASA_CREDENTIALS") or os.path.join(os.environ.get("CREDENTIALS_DIRECTORY", ""), "kasa")
    user, password = credentials(path)
    from kasa import Credentials, Device, DeviceConfig, DeviceConnectionParameters  # the logger's host only

    def config(kind):
        return DeviceConfig(host=host, credentials=Credentials(user, password),
                            connection_type=DeviceConnectionParameters.from_dict(kind))

    if pinning:
        async def first():
            for kind in KLAP_TYPES:
                checked_pin({"connection_type": kind, "device_id": "-"})
                try:
                    dev = await Device.connect(config=config(kind))
                except Exception as e:
                    log(pin_failure(kind, e, user, password))
                    continue
                try:
                    await dev.update()
                    return pin_of(dev)
                finally:
                    await dev.disconnect()
            raise SystemExit("no KLAP connection type answered: not pinned")
        pin = asyncio.run(first())
        with os.fdopen(os.open(argv[1], NOFOLLOW | os.O_EXCL, 0o640), "w", encoding="utf-8") as f:
            json.dump(pin, f, indent=2)
            f.write("\n")
        log("pinned the plug at %s: %s" % (host, pin["connection_type"].get("encryption_type")))
        return
    label = os.environ.get("KASA_LABEL", "")
    if not re.fullmatch(r"[a-z0-9-]{1,32}", label):
        sys.exit("KASA_LABEL must be lowercase letters, digits and -")
    pin = load_pin(os.environ.get("KASA_PIN", ""))
    out = checked_out(argv[0])

    async def connect():
        dev = await Device.connect(config=config(pin["connection_type"]))
        await dev.update()
        same_plug(dev, pin)
        if ENERGY not in dev.modules:
            raise LookupError("the plug gives no energy readings")
        return dev

    log("reading the pinned plug into %s as %s" % (out, label))
    asyncio.run(run(connect, Writer(out, label), time.time, asyncio.sleep, log))


if __name__ == "__main__":
    main(sys.argv[1:])
