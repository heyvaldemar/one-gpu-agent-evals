#!/usr/bin/env python3
"""Every promise the tests make, broken on a copy, has to be noticed.

A test that cannot fail is not a test. Each line of tests/plants.tsv names a
file, a piece of it, and what to put there instead; each one breaks a
behaviour the tests assert. This runs the test command on an untouched copy,
which has to pass, then on one copy per plant, each of which has to fail. A
plant whose text is no longer in the file fails the run too, so the tests
cannot fall behind the code unnoticed.

    ./tests/plant-violations.py -- <the test command, run inside each copy>

A literal {dir} in the command is replaced by the copy's path. PLANTS names
another table than tests/plants.tsv, for a test with breaks of its own. The
copies leave out .git and .cache: the verified releases and the weights stay
where they are, and the test command is told where (FLAGSHIP, SOURCES_CACHE).

PLANT_JOBS is how many plants run side by side, each in its own copy: a number,
or `cores`. It is 1 unless a test says otherwise, because a test that holds a
fixed port, a container's name or a count of seconds would fail for the company
and its plants would all look caught. So as many untouched copies have to pass
side by side first. The results are printed in the table's order as they come.
The script is the inference gateway's, with .cache left out.
"""
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(cmd, d):
    argv = [a.replace("{dir}", d) for a in cmd]
    return subprocess.run(argv, cwd=d, capture_output=True, text=True, stdin=subprocess.DEVNULL)


def copy():
    work = tempfile.mkdtemp(prefix="plant-")
    shutil.copytree(ROOT, work, dirs_exist_ok=True, symlinks=True, ignore=shutil.ignore_patterns(".git", ".cache"))
    return work


def untouched(cmd):
    work = copy()
    try:
        return run(cmd, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def planted(cmd, fname, old, new, what):
    """One plant in a copy of its own: what became of it, and the line that says so."""
    work = copy()
    try:
        path = os.path.join(work, fname)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if old not in text:
            return "stale", "  STALE   %s: the text this plant breaks is no longer in %s" % (what, fname)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))
        if run(cmd, work).returncode == 0:
            return "missed", "  MISSED  %s" % what
        return "caught", "  caught  %s" % what
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    if "--" not in sys.argv or sys.argv.index("--") == len(sys.argv) - 1:
        sys.exit(__doc__)
    cmd = sys.argv[sys.argv.index("--") + 1:]
    plants = []
    table = os.environ.get("PLANTS", os.path.join("tests", "plants.tsv"))
    with open(os.path.join(ROOT, table), encoding="utf-8") as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            plants.append([json.loads(x) for x in line.rstrip("\n").split("\t")])
    if not plants:
        sys.exit("%s has no plants: a test nothing tries to break proves nothing" % table)

    jobs = os.environ.get("PLANT_JOBS", "1")
    jobs = (os.cpu_count() or 1) if jobs == "cores" else max(1, int(jobs))
    count = {"caught": 0, "missed": 0, "stale": 0}
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        for r in pool.map(lambda _: untouched(cmd), range(jobs)):
            if r.returncode != 0:
                print(r.stdout[-3000:] + r.stderr[-3000:])
                sys.exit("the untouched code does not pass its own tests" + (", %d copies side by side" % jobs if jobs > 1 else ""))
        print("  ok      the untouched code passes" + (", %d copies side by side" % jobs if jobs > 1 else ""), flush=True)
        for status, said in pool.map(lambda plant: planted(cmd, *plant), plants):
            count[status] += 1
            print(said, flush=True)
    print("%d plants: %d caught, %d missed, %d stale" % (len(plants), count["caught"], count["missed"], count["stale"]))
    sys.exit(1 if (count["missed"] or count["stale"]) else 0)


if __name__ == "__main__":
    main()
