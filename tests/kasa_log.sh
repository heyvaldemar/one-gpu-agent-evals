#!/usr/bin/env bash
# tests/kasa_log.sh - the wall-power logger (power/kasa_log.py) against a fake
# plug, with no plug and no python-kasa. It must hold that:
#   - the logger only reads: the only calls on the plug are an update and a
#     disconnection, and nothing in it can switch the plug, set a schedule or
#     a timer, query it raw or reach a call by name;
#   - a reading becomes one row in that UTC day's file, under one header, and
#     a new UTC day starts a new file, whatever the machine's time zone;
#   - last-ok moves on a good reading only, and a failed reading writes no row;
#   - a failure is logged by its class name only, never its text;
#   - the credentials file is read, and a missing line is named, never a value.
# tests/kasa-log-plants.tsv breaks the logger in turn; this test must notice.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap '/bin/rm -rf "$work"' EXIT
failed=0
pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failed=1; }
check() { # check NAME-ON-PASS NAME-ON-FAIL: the python on stdin decides
  if TZ=Etc/GMT+8 python3 -I - "$ROOT/power/kasa_log.py" "$work"; then pass "$1"; else fail "$2"; fi
}

check "the logger only reads: an update and a disconnection are the only calls on the plug" \
      "the logger can do more to the plug than read it" <<'PY'
import ast, re, sys
tree = ast.parse(open(sys.argv[1]).read())
forbidden = re.compile(r"^(turn_on|turn_off|set_\w*|reboot|factory_reset|query|_query\w*|protocol|wifi_\w*"
                       r"|update_credentials|\w*schedule\w*|\w*countdown\w*|\w*timer\w*|state)$")
names = [n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)]
names += [n.id for n in ast.walk(tree) if isinstance(n, ast.Name)]
bad = [x for x in names if forbidden.match(x)]
calls = [n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
bad += [c for c in calls if c in ("getattr", "setattr", "eval", "exec", "__import__", "compile")]
on_dev = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
          and isinstance(n.value, ast.Name) and n.value.id == "dev"}
on_energy = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
             and isinstance(n.value, ast.Name) and n.value.id == "e"}
ok = (not bad and on_dev <= {"update", "modules", "disconnect"}
      and on_energy <= {"current_consumption", "voltage", "current", "consumption_total"})
sys.exit(0 if ok else 1)
PY

check "a reading is one row of that UTC day's file under one header, and a new UTC day starts a new file" \
      "rows, headers or day files are not what one reading a row by the UTC day makes" <<'PY'
import asyncio, importlib.util, os, sys
spec = importlib.util.spec_from_file_location("kasa_log", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
out = os.path.join(sys.argv[2], "rows")
os.makedirs(out)
class Energy:
    current_consumption, voltage, current, consumption_total = 312.5, 120.1, 2.61, 4.2
class Plug:
    modules = {"Energy": Energy()}
    async def update(self): pass
    async def disconnect(self): pass
t = [1765583995.25]  # 2025-12-12T23:59:55.250Z
def clock():
    t[0] += 0.01
    return t[0]
async def sleep(s):
    t[0] += s
async def connect():
    return Plug()
asyncio.run(m.run(connect, m.Writer(out, "station"), clock, sleep, lambda s: None, period=2.0, count=5))
a = open(os.path.join(out, "station-2025-12-12.csv")).read().splitlines()
b = open(os.path.join(out, "station-2025-12-13.csv")).read().splitlines()
ok = (sorted(os.listdir(out)) == ["station-2025-12-12.csv", "station-2025-12-13.csv", "station.last-ok"]
      and a[0] + "\n" == m.HEADER and b[0] + "\n" == m.HEADER and len(a) == 4 and len(b) == 3
      and a[1].startswith("2025-12-12T23:59:55.") and a[1].endswith("Z,312.5,120.1,2.61,4.2,10")
      and b[1].startswith("2025-12-13T00:00:01.")
      and open(os.path.join(out, "station.last-ok")).read().startswith("2025-12-13T00:00:03."))
sys.exit(0 if ok else 1)
PY

check "a failed reading writes no row, leaves last-ok, is logged by its class only, and is connected again" \
      "a failed reading wrote a row, moved last-ok, logged its text, or was not connected again" <<'PY'
import asyncio, importlib.util, os, sys
spec = importlib.util.spec_from_file_location("kasa_log", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
out = os.path.join(sys.argv[2], "fails")
os.makedirs(out)
class Energy:
    current_consumption, voltage, current, consumption_total = 40.0, None, None, None
answers = ["ok", "fail", "ok"]
connects, disconnects = [], []
class Plug:
    modules = {"Energy": Energy()}
    async def update(self):
        if answers.pop(0) == "fail":
            raise RuntimeError("handshake refused for planted-account-text")
    async def disconnect(self):
        disconnects.append(1)
t = [1765540800.0]  # 2025-12-12T12:00:00Z
def clock():
    return t[0]
slept, logged = [], []
async def sleep(s):
    slept.append(s)
    t[0] += s
async def connect():
    connects.append(1)
    return Plug()
class Watched(m.Writer):
    oks = []
    def ok(self, t):
        self.oks.append(m.stamp(t))
        super().ok(t)
# One run: a good reading, a failed one, a good one on a new connection.
asyncio.run(m.run(connect, Watched(out, "station"), clock, sleep, logged.append, period=1.0, count=3))
rows = open(os.path.join(out, "station-2025-12-12.csv")).read().splitlines()
ok = (len(rows) == 3 and rows[1].endswith(",40.0,,,,0") and rows[2].startswith("2025-12-12T12:00:06.")
      and Watched.oks == ["2025-12-12T12:00:00.000Z", "2025-12-12T12:00:06.000Z"]
      and len(logged) == 1 and "RuntimeError" in logged[0] and "planted" not in logged[0]
      and slept == [1.0, 5, 1.0] and len(connects) == 2 and disconnects == [1]
      and open(os.path.join(out, "station.last-ok")).read().startswith("2025-12-12T12:00:06."))
sys.exit(0 if ok else 1)
PY

check "the credentials file is read, and a missing line is named without a value" \
      "the credentials file is misread, or a missing line is not named, or a value is shown" <<'PY'
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("kasa_log", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
good = os.path.join(sys.argv[2], "good")
open(good, "w").write("KASA_USERNAME=someone@example.invalid\nKASA_PASSWORD=pa=ss word\n")
half = os.path.join(sys.argv[2], "half")
open(half, "w").write("KASA_USERNAME=someone@example.invalid\n")
ok = m.credentials(good) == ("someone@example.invalid", "pa=ss word")
try:
    m.credentials(half)
    ok = False
except SystemExit as e:
    ok = ok and "KASA_PASSWORD" in str(e) and "someone" not in str(e)
sys.exit(0 if ok else 1)
PY

exit "$failed"
