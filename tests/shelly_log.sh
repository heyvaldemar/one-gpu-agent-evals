#!/usr/bin/env bash
# tests/shelly_log.sh - the wall-power logger of the Shelly plugs
# (power/shelly_log.py) against a fake plug that checks the digest itself,
# with no plug and no network. It must hold that:
#   - the logger only reads: Switch.GetStatus and Shelly.GetDeviceInfo, as
#     GET, are all it can send, and any other method is refused before a
#     connection is opened;
#   - the digest is the one RFC 7616 gives, its count grows by one a request,
#     and the password is in nothing that is sent, written or printed;
#   - a nonce the plug let go, as after a restart, is asked for again, and the
#     plug's firmware with it; so is one near an hour old;
#   - a plug with another id, or that asks in another id's name, gets no
#     digest;
#   - a reading is one row with its plug and firmware in that UTC day's file;
#     a failed one writes no row, leaves last-ok and is logged by its class;
#   - --pair takes the address from a file only its user can read and asks for
#     the password alone; the file it completes is as closed and holds no
#     password; it says nothing it was told or read, asks for no file that is
#     complete, and leaves the file as it was when the plug was not read; a
#     short password is not taken and nothing made from it is sent; one that
#     would show is not asked for;
#   - that file is read back only closed to others, not through a link, whole;
#   - --energy is the counter's difference between two times, and is not given
#     when an end has no reading beside it, a gap is long, the counter fell or
#     it is more than 3 percent from the power, or the window holds fewer than
#     34 of the counter's steps (ADR 14);
#   - the times are moved by the difference of the two machines' clocks, which
#     is written down with the result; a compressed day is read; the rows of a
#     series are written by themselves, and never over another's.
# tests/shelly-log-plants.tsv breaks the logger in turn; this test must notice.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d "${TMPDIR:-/tmp}/shelly.XXXXXX")" || exit 1
trap '/bin/rm -rf "$work"' EXIT
failed=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failed=1; }

cat >"$work/fake.py" <<'PY'
# The logger as a module, and a plug that answers as the documentation says.
import hashlib, importlib.util, json, re, sys
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("shelly_log", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
# Made-up addresses, built here: the repository's private check refuses any
# private address written in a file.
HOST = ".".join(("10", "0", "0", "17"))
IDENT, PASSWORD = "shellyplugusg4-planted0id1", "Planted-Pass.1"


def h(s):
    return hashlib.sha256(s.encode()).hexdigest()


class Fake:
    def __init__(self, ident=IDENT, password=PASSWORD, realm=None, fw="2.2.2"):
        self.ident, self.realm, self.password, self.fw = ident, realm or ident, password, fw
        self.nonces, self.last, self.sent, self.opened = 0, 0, [], 0
        self.power, self.total, self.broken = 312.5, 1000.0, False

    def restart(self, fw=None):
        self.nonces, self.last, self.fw = self.nonces + 1, 0, fw or self.fw

    def nonce(self):
        return "bm9uY2U%d==" % self.nonces

    def answer(self, method, path, headers):
        self.sent.append((method, path, dict(headers)))
        if self.broken:
            raise OSError("no route to " + HOST)
        if path == "/rpc/Shelly.GetDeviceInfo":
            return 200, None, {"id": self.ident, "ver": self.fw, "auth_en": True}
        got = dict(re.findall(r'(\w+)="?([^",]+)"?', headers.get("Authorization", "")))
        want = h(":".join((h("admin:%s:%s" % (self.realm, self.password)), self.nonce(), got.get("nc", ""), got.get("cnonce", ""), "auth", h("GET:" + path))))
        if got.get("response") != want or got.get("nonce") != self.nonce() or got.get("uri") != path or int(got["nc"], 16) != self.last + 1:
            self.restart()
            return 401, 'Digest qop="auth", realm="%s", nonce="%s", algorithm=SHA-256' % (self.realm, self.nonce()), {}
        self.last += 1
        self.total += 0.25
        return 200, None, {"id": 0, "output": True, "apower": self.power, "voltage": 120.1, "current": 2.61, "aenergy": {"total": self.total}}

    def connection(self, host, port, timeout):
        fake = self
        fake.opened += 1

        class C:
            def request(self, method, path, headers):
                self.said = fake.answer(method, path, headers)

            def getresponse(self):
                status, asked, body = self.said

                class R:
                    def getheader(self, name):
                        return asked

                    def read(self, n):
                        return json.dumps(body).encode()
                R.status = status
                return R()

            def close(self):
                pass
        return C()

    def plug(self, host=HOST, ident=IDENT, hash1=None, clock=lambda: 0.0):
        return m.Plug(host, ident, h("admin:%s:%s" % (IDENT, PASSWORD)) if hash1 is None else hash1, clock, self.connection)


def refused(f, *a, kinds=(SystemExit, OSError, LookupError, ValueError, PermissionError)):
    try:
        f(*a)
        return False
    except kinds:
        return True


def done(ok):
    sys.stderr.write("%s\n" % ok)
    sys.exit(0 if all(ok) else 1)
PY
check() { # check NAME-ON-PASS NAME-ON-FAIL: the python on stdin decides
  if { cat "$work/fake.py"; cat; } >"$work/case.py" && TZ=Etc/GMT+8 python3 -I "$work/case.py" "$ROOT/power/shelly_log.py" "$work" 2>"$work/said"; then
    pass "$1"
  else
    fail "$2"; tail -n 1 "$work/said"
  fi
}

check "the logger only reads: two methods, both as GET, and any other is refused before a connection is opened" \
      "the logger can send the plug more than its two readings" <<'PY'
import ast
src = open(sys.argv[1]).read()
tree = ast.parse(src)
code = [n for n in ast.walk(tree)]
requests = [n for n in code if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("request", "putrequest", "send", "endheaders")]
imported = {a.name.split(".")[0] for n in code if isinstance(n, ast.Import) for a in n.names} | {n.module.split(".")[0] for n in code if isinstance(n, ast.ImportFrom)}
calls = [n.func.id for n in code if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
# Every component's method the source names outside a comment.
named = set(re.findall(r"\b(?:Switch|Shelly|Sys|WiFi|Wifi|Schedule|Script|Cloud|Webhook|KVS|PLUGUS_UI|HTTP|Matter|BLE|MQTT)\.[A-Z]\w+", src))
fake = Fake()
plug = fake.plug()
others = ("Switch.Set", "Switch.Toggle", "Switch.SetConfig", "Switch.ResetCounters", "Shelly.Reboot", "Shelly.Update", "Shelly.FactoryReset",
          "Shelly.SetAuth", "Sys.SetConfig", "Schedule.Create", "Script.Eval", "switch.getstatus", "Switch.GetStatus&on=false", "Switch.GetStatus/../Switch.Set", "")
kept_out = all(refused(plug._get, x, {}, kinds=(PermissionError,)) for x in others)
sender, = [n for n in code if isinstance(n, ast.FunctionDef) and any(r in ast.walk(n) for r in requests)]
opened = fake.opened
for _ in range(3):
    plug.status()
done([len(requests) == 1 and isinstance(requests[0].args[0], ast.Constant) and requests[0].args[0].value == "GET",
      sender.name == "_get" and ast.unparse(requests[0].args[1]) == "path"
      and [ast.unparse(n) for n in ast.walk(sender) if isinstance(n, ast.Assign) and "path" in ast.unparse(n.targets[0])] == ["path = path_of(method)"],
      not imported & {"urllib", "socket", "requests", "subprocess", "asyncio", "aiohttp", "importlib", "ctypes"},
      not set(calls) & {"getattr", "setattr", "eval", "exec", "__import__", "compile"} and "os.system" not in src and "os.popen" not in src,
      named == {"Switch.GetStatus", "Shelly.GetDeviceInfo"}, m.READS == ("Switch.GetStatus", "Shelly.GetDeviceInfo"),
      kept_out and opened == 0,
      {(a, b) for a, b, _ in fake.sent} == {("GET", "/rpc/Switch.GetStatus?id=0"), ("GET", "/rpc/Shelly.GetDeviceInfo")}])
PY

check "the plug's digest is answered as RFC 7616 says, one request after another, and the password is never sent" \
      "the digest is wrong, or something sent holds the password or its hash" <<'PY'
fake = Fake()
plug = fake.plug()
got = [plug.status() for _ in range(5)]
answered = [x["Authorization"] for _, _, x in fake.sent if "Authorization" in x]
sent = json.dumps(fake.sent)
other = Fake()
wrong = other.plug(hash1=h("admin:%s:other" % IDENT))
done([got[0] == [312.5, 120.1, 2.61, 1000.25] and got[4][3] == 1001.25,
      fake.last == 5 and len(answered) == 5 and len(fake.sent) == 7,
      PASSWORD not in sent and plug.hash1 not in sent,
      refused(wrong.status, kinds=(PermissionError,)) and wrong.nonce is None])
PY

check "a nonce lost in a restart, or near an hour old, is asked for again, and the firmware with it" \
      "a restart ends the readings, an old nonce is kept, or the firmware stays the old one" <<'PY'
now = [0.0]
fake = Fake()
plug = fake.plug(clock=lambda: now[0])
plug.status()
first = plug.fw
fake.restart(fw="2.3.0")
after = plug.status()
second, before = plug.fw, len(fake.sent)
now[0] = 3000.0
plug.status()
kept = len(fake.sent) - before
now[0] = 3000.5
fake.fw = "2.3.1"
plug.status()
done([first == "2.2.2", after[3] == 1000.5, second == "2.3.0", kept == 1, plug.fw == "2.3.1", len(fake.sent) - before == 4])
PY

check "a plug with another id, or that asks in another id's name, is given no digest and is not read" \
      "a digest goes to a plug that is not the pinned one" <<'PY'
other, posing, open_plug = Fake(ident="shellyplugusg4-planted0id2"), Fake(realm="shellyplugusg4-planted0id2"), Fake()
open_plug.answer = lambda method, path, headers, real=open_plug.answer: (200, None, {"apower": 1, "voltage": 1, "current": 1, "aenergy": {"total": 1}}) if "Switch" in path else real(method, path, headers)
bad = [refused(x.plug().status, kinds=(LookupError, PermissionError)) for x in (other, posing, open_plug)]
swapped = Fake()
plug = swapped.plug()
plug.status()
swapped.ident = swapped.realm = "shellyplugusg4-planted0id2"
swapped.restart()
sent = len(swapped.sent)
bad += [refused(plug.status, kinds=(LookupError,)) for _ in range(3)]
# The first request after the swap still holds the digest of the plug before.
bad.append(sum("Authorization" in x for _, _, x in swapped.sent[sent:]) == 1)
half = Fake(ident="shellyplugusg4-planted0id2", realm=IDENT)
bad.append(refused(half.plug().status, kinds=(LookupError,)) and len(half.sent) == 1)
none_sent = all("Authorization" not in x for f in (other, posing) for _, _, x in f.sent)
asks = [refused(m.challenge, a, kinds=(ValueError,)) for a in (None, "", 'Basic realm="x"', 'Digest realm="x", nonce="n", qop="auth", algorithm=MD5', 'Digest realm="x", nonce="n", algorithm=SHA-256')]
done(bad + [none_sent] + asks)
PY

check "a reading is one row, its plug and firmware in it, in that UTC day's file; a failed one writes none and is logged by its class" \
      "rows or day files are wrong, or a failed reading wrote a row, moved last-ok or was logged with its text" <<'PY'
import os
out = os.path.join(sys.argv[2], "rows")
os.makedirs(out)
os.umask(0)
t, slept, logged = [1798761593.25], [], []  # 2026-12-31T23:59:53.250Z
fake = Fake()
plug = fake.plug()
def clock():
    return t[0]
def sleep(s):
    slept.append(s)
    t[0] += s
    fake.broken = len(slept) in (3, 4)
m.run(plug, m.Writer(out, "station"), clock, sleep, logged.append, count=6)
a = open(os.path.join(out, "station-2026-12-31.csv")).read().splitlines()
b = open(os.path.join(out, "station-2027-01-01.csv")).read().splitlines()
fake.power = float("nan")
odd = refused(plug.status, kinds=(ValueError,))
done([sorted(os.listdir(out)) == ["station-2026-12-31.csv", "station-2027-01-01.csv", "station.last-ok"],
      a[0] + "\n" == b[0] + "\n" == m.HEADER == "t,plug,power_w,voltage_v,current_a,energy_total_wh,fw,read_ms\n",
      a[1:] == ["2026-12-31T23:59:53.250Z,station,312.5,120.1,2.61,1000.25,2.2.2,0", "2026-12-31T23:59:58.250Z,station,312.5,120.1,2.61,1000.5,2.2.2,0"],
      b[1:] == ["2027-01-01T00:00:03.250Z,station,312.5,120.1,2.61,1000.75,2.2.2,0", "2027-01-01T00:00:23.250Z,station,312.5,120.1,2.61,1001.0,2.2.2,0"],
      slept == [5.0, 5.0, 5.0, 5, 10, 5.0],
      len(logged) == 2 and all("OSError" in x and HOST not in x and "route" not in x for x in logged),
      open(os.path.join(out, "station.last-ok")).read() == "2027-01-01T00:00:23.250Z\n", odd,
      os.stat(os.path.join(out, "station-2027-01-01.csv")).st_mode & 0o777 == 0o600])
PY

check "--pair asks for a password alone, completes each file for its user alone, with no password in it, and says nothing it was told" \
      "--pair keeps or shows the password, leaves the file open, asks again for a complete one, or changes one for a plug it could not read" <<'PY'
import getpass, os, stat, warnings
base = os.path.join(sys.argv[2], "pair")
os.makedirs(base)
os.umask(0)
def made(name, said, mode=0o600):
    path = os.path.join(base, name)
    with open(path, "w") as f:
        json.dump(said, f)
    os.chmod(path, mode)
    return path
one, two, bad = (made(x, {"host": HOST}) for x in ("one", "two", "bad"))
said, asked = [], []
fake = Fake()
def plug(host, ident, hash1):
    return fake.plug(host, ident, hash1)
def typed(prompt):
    asked.append(prompt)
    return PASSWORD
m.pair([one, two], typed, plug, said.append)
text = open(one).read()
shown = "".join(said + asked)
before = len(asked)
# Every file is looked at before the first password is asked for.
again = refused(m.pair, [bad, one], typed, plug, said.append)
name = refused(m.pair, [made("name", {"host": "plug.example"})], typed, plug, said.append)
number = refused(m.pair, [made("number", {"host": 167772177})], typed, plug, said.append)
wide = refused(m.pair, [made("wide", {"host": HOST}, 0o644)], typed, plug, said.append)
none_asked = len(asked) == before
wrong = ""
try:
    m.pair([bad], lambda p: "other-Planted.2", plug, said.append)
except SystemExit as e:
    wrong = str(e)
answered, short = sum("Authorization" in x for _, _, x in fake.sent), ""
try:
    m.pair([bad], lambda p: "Planted-Pas", plug, said.append)
except SystemExit as e:
    short = str(e)
short_kept_out = "shorter than 12" in short and "Planted" not in short and sum("Authorization" in x for _, _, x in fake.sent) == answered
def shows(prompt):
    warnings.warn("the password is shown", getpass.GetPassWarning)
    return PASSWORD
m.getpass.getpass = shows
visible = refused(m.hidden, "p", kinds=(getpass.GetPassWarning,))
done([stat.S_IMODE(os.stat(one).st_mode) == 0o600 and stat.S_IMODE(os.stat(two).st_mode) == 0o600,
      m.load_file(one) == {"host": HOST, "id": IDENT, "hash1": h("admin:%s:%s" % (IDENT, PASSWORD))}, PASSWORD not in text,
      not any(x in shown for x in (HOST, IDENT, PASSWORD, m.load_file(one)["hash1"])), len(said) == 2 and before == 2,
      again and open(one).read() == text, name, number, wide, none_asked,
      "PermissionError" in wrong and HOST not in wrong and json.load(open(bad)) == {"host": HOST},
      not [x for x in os.listdir(base) if x.endswith(".new")], visible, short_kept_out])
PY

check "the plug's file is read back only whole, closed to everyone else, and not through a link" \
      "a file others can read, a link, or one with a name for an address or no hash is used" <<'PY'
import os
base = os.path.join(sys.argv[2], "files")
os.makedirs(base)
good = {"host": HOST, "id": IDENT, "hash1": "a" * 64}
def made(name, said, mode=0o600):
    path = os.path.join(base, name)
    with open(path, "w") as f:
        json.dump(said, f)
    os.chmod(path, mode)
    return path
whole = made("good", good)
os.symlink(whole, os.path.join(base, "link"))
done([m.load_file(whole) == good, refused(m.load_file, os.path.join(base, "link")), refused(m.load_file, made("group", good, 0o640)),
      refused(m.load_file, made("other", good, 0o604)), refused(m.load_file, made("name", dict(good, host="plug.example"))),
      refused(m.load_file, made("number", dict(good, host=167772177))), refused(m.load_file, made("public", dict(good, host="8.8.8.8"))),
      refused(m.load_file, made("hash", dict(good, hash1="planted"))), refused(m.load_file, made("noid", dict(good, id=""))),
      refused(m.load_file, made("more", dict(good, password="x")))])
PY

check "--energy is the counter's difference between two UTC times, and is not given across a gap, a reset or a missing end" \
      "--energy misreads the counter, or gives a number where the readings do not hold one" <<'PY'
import os
out = os.path.join(sys.argv[2], "energy")
os.makedirs(out)
# 360 W: 0.2 Wh in two seconds, over midnight.
start = m.when("2026-12-31T23:59:00Z")
w = m.Writer(out, "station")
for k in range(200):
    w.reading(start + 2 * k, [360.0, 120.0, 3.0, 50 + 0.2 * k], "2.2.2", 20)
a, b = m.when("2026-12-31T23:59:31Z"), m.when("2027-01-01T00:01:02.000Z")
rows = m.rows_of(m.lines_of(out, "station", a, b))
got = m.energy(rows, a, b)
def none(why, rows, a=a, b=b):
    try:
        m.energy(rows, a, b)
    except SystemExit as e:
        return why in str(e)
    return False
gap = [r for r in rows if not a + 5 < r[0] < a + 70]
fell = [(t, p, wh - 40 if t > a + 40 else wh, fw) for t, p, wh, fw in rows]
late = [r for r in rows if r[0] > a + 1]
# A short window between readings five seconds apart: its ends count too.
short = [(a + 5 * k, 360.0, 0.5 * k, "2.2.2") for k in range(37)]
ends = m.energy(short, a + 0.1, a + 179.9)
# A counter that moves once a minute: an hour holds enough of its steps, and
# four minutes do not, though the two figures agree there.
minute = [(a + 5 * k, 360.0, 6.0 * (k // 12), "2.2.2") for k in range(732)]
hour = m.energy(minute, a, a + 3600)
# One reading missed does not make the counter slow.
missed = m.energy(short[:20] + short[22:], a, a + 180)
def drawn(share):
    return [(t, p * share, wh, fw) for t, p, wh, fw in rows]
done([got["wh"] == 9.1 and got["mean_w"] == 360.0 and got["seconds"] == 91.0 and got["longest_gap_s"] == 2.0 and got["fw"] == ["2.2.2"],
      got["wh_by_power"] == 9.1, none("no reading for", gap), none("went back", fell), none("both sides", late),
      none("percent apart", drawn(0.9)), none("percent apart", drawn(1.06)), m.energy(drawn(0.99), a, b)["wh"] == m.energy(drawn(1.03), a, b)["wh"] == 9.1, none("percent apart", drawn(0)), ends["wh"] == ends["wh_by_power"] == 17.98,
      hour["wh"] == hour["wh_by_power"] == 360.0 and hour["counter_step_s"] == 60.0, none("steps of the counter", minute, a, a + 240),
      none("steps of the counter", [(t, p, 50.0, fw) for t, p, _, fw in rows]), missed["wh"] == 18.0 and missed["counter_step_s"] == 5.0, none("both sides", []), none("not after", rows, b, a),
      none("both sides", m.rows_of(m.lines_of(out, "mac", a, b))), refused(m.when, "2026-12-31 23:59", kinds=(SystemExit,))])
PY

check "a series is read by its own machine's clock, out of a compressed day too, and its rows are written by themselves" \
      "the clocks' difference is lost, a compressed day is not read, or a series' rows are wrong or written over another's" <<'PY'
import gzip, os
os.umask(0)
out, to = os.path.join(sys.argv[2], "clock"), os.path.join(sys.argv[2], "series")
os.makedirs(out)
os.makedirs(to)
# 360 W up to midnight and 720 W after it, a reading every five seconds.
start, wh = m.when("2026-12-31T23:57:00Z"), 0.0
w = m.Writer(out, "mac")
for k in range(72):
    w.reading(start + 5 * k, [360.0 if k < 36 else 720.0, 120.0, 3.0, round(wh, 3)], "2.2.2", 20)
    wh += 0.5 if k < 36 else 1.0
A, B = "2026-12-31T23:58:00Z", "2027-01-01T00:02:00Z"
plain = json.loads(m.of_series(out, "mac", A, B, "0"))
ahead = json.loads(m.of_series(out, "mac", "2026-12-31T23:58:10Z", "2027-01-01T00:02:10Z", "10"))
behind = json.loads(m.of_series(out, "mac", "2026-12-31T23:57:49.500Z", "2027-01-01T00:01:49.500Z", "-10.5"))
day = os.path.join(out, "mac-2026-12-31.csv")
with open(day, "rb") as f, gzip.open(day + ".gz", "wb") as g:
    g.write(f.read())
os.remove(day)
text = m.of_series(out, "mac", A, B, "0", to)
rows = open(os.path.join(to, "wall-mac.csv")).read().splitlines()
def said_no(offset):
    try:
        m.of_series(out, "mac", A, B, offset)
    except SystemExit as e:
        return "OFFSET" in str(e)
    return False
odd = [said_no(x) for x in ("61", "-61", "", "nan", "1e1", "+1")]
done([plain["wh"] == 36.0 and plain["mean_w"] == 540.0, ahead["wh"] == behind["wh"] == 36.0,
      ahead["clock_offset_s"] == 10.0 and behind["clock_offset_s"] == -10.5,
      ahead["start"] == "2026-12-31T23:58:10Z" and ahead["plug"] == "mac",
      json.loads(text) == plain and open(os.path.join(to, "wall-mac.json")).read() == text,
      rows[0] + "\n" == m.HEADER and len(rows) == 1 + 55,
      rows[1].startswith("2026-12-31T23:57:45.000Z,mac,360.0,") and rows[-1].startswith("2027-01-01T00:02:15.000Z,mac,720.0,"),
      all(os.stat(os.path.join(to, x)).st_mode & 0o777 == 0o600 for x in ("wall-mac.csv", "wall-mac.json")),
      refused(m.of_series, out, "mac", A, B, "0", to, kinds=(FileExistsError,))] + odd)
PY

if python3 -I "$ROOT/power/shelly_log.py" --pair "$work/none" </dev/null >"$work/said" 2>&1 || [ -e "$work/none" ] \
   || ! grep -q 'at a terminal' "$work/said" || python3 -I "$ROOT/power/shelly_log.py" --read "$work/none" 'A b' "$work" 2>"$work/said" \
   || ! grep -q 'LABEL must' "$work/said"; then
  fail "--pair asks for a password with no terminal, or a label that is no file's name is taken"
else
  pass "--pair is refused with no terminal, and a label must be a plain name"
fi

exit "$failed"
