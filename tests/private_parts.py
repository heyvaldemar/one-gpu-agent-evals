#!/usr/bin/env python3
"""private_check.py finds in a file what reading every line of it finds.

It searches the whole text for hints first and reads only the lines that hold
one. Here both ways read the same made-up files: lines put together from the
pieces a finding is made of and from what stands close to one, with the ends of
line Python knows. The same findings have to come from both, and there have to
be some of every kind. The addresses and the times are put together when this
runs, so that this file passes the check itself.
"""
import os
import random
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import private_check as pc  # noqa: E402

KINDS = {"the name of a machine or of its domain", "an address in a private range", "a time with a local offset, not UTC",
         "an IPv6 link-local or unique local address"}


def piece(r):
    octet = lambda: str(r.choice((0, 1, 9, 10, 16, 31, 64, 100, 127, 168, 172, 192, 254, 255, 256)))
    v4 = lambda: ".".join([r.choice(("10", "172", "192", "100", "169", "8", "010", "203")), r.choice(("168", "254", "16", "31", "64", "0")), octet(), octet()])
    v6 = lambda: r.choice(("fe80", "FE8a", "febf", "fec0", "fc00", "fdAB", "fd", "ff02", "2001")) + r.choice((":", "::")) + r.choice(("1", "a:b", "1:2:3:4:5:6:7", ""))
    when = lambda: "2027-01-0%d%s0%d:%02d%s" % (r.randint(1, 9), r.choice("T "), r.randint(0, 9), r.randint(0, 59), r.choice(("", ":07", ":07.25")))
    offset = lambda: r.choice(("", " ")) + r.choice("+-") + r.choice(("00", "05", "03")) + r.choice(("", ":")) + r.choice(("00", "30")) + r.choice(("", "", "1"))
    return r.choice((
        v4, v6, lambda: when() + offset(), lambda: when() + "Z", lambda: when() + r.choice(("", "\n")) + offset(),
        lambda: r.choice(pc.NAMES), lambda: r.choice(pc.NAMES).upper(), lambda: r.choice(pc.NAMES) + r.choice(("-2", "x", ".")),
        lambda: "%s.%02d.%03d.%03d I " % (r.choice(("10", "172", "0")), r.randint(0, 59), r.randint(0, 999), r.randint(0, 999)),
        lambda: r.choice(("slot", "version 10.5", "sha256", "{\"a\": 1}", "\u0130", "\u212a", "x.", "-"))))()


def made(r):
    out = []
    for _ in range(400):
        out.append("".join(piece(r) + r.choice(("", " ", " ", ",", "\"")) for _ in range(r.choice((0, 1, 1, 2, 3)))))
        out.append(r.choice(("\n",) * 8 + ("\r\n", "\x0b", "\x1c", "\x85", "\u2028")))
    text = "".join(out)
    # A letter that is two in lower case has the whole file read, so most files go without it.
    return text if r.random() < 0.1 else text.replace("\u0130", "I")


def main():
    r, kinds, wrong, lines = random.Random(7), {}, 0, 0
    with tempfile.TemporaryDirectory() as d:
        for k in range(150):
            path = os.path.join(d, "made.log" if k % 2 else "made.txt")
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(made(r))
            text = open(path, encoding="utf-8").read()
            every, quick = pc.read(text, path.endswith(".log")), pc.findings(path)
            lines += len(text.splitlines())
            wrong += every != quick
            for _, what in every:
                kinds[what] = kinds.get(what, 0) + 1
    if wrong:
        print("FAIL  private: in %d of 150 made-up files the quick way does not find what reading every line finds" % wrong)
        return 1
    if set(kinds) != KINDS:
        print("FAIL  private: the made-up files hold no finding of some kind: %s" % ", ".join(sorted(KINDS - set(kinds))))
        return 1
    print("PASS  private: the quick way finds what reading every line finds, in %d made-up lines with %d findings of %d kinds" % (lines, sum(kinds.values()), len(kinds)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
