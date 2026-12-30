#!/usr/bin/env python3
"""long_context_granite_bench.py - ADR 9's bench by the rule of ADR 11, the
same question asked of a second model.

    long_context_granite_bench.py text
    long_context_granite_bench.py run MODEL_URL MODEL EMBED_URL OUT

mac-questions/long_context_bench.py says what each does, and does it: this file
only hands it mac-questions/long-context-granite.json in place of its own rule.
That file is in the key of ADR 9's trial and in its records, so it is called
from here and not changed.
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("long_context_bench", os.path.join(ROOT, "mac-questions", "long_context_bench.py"))
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)
theirs = bench.load
bench.RULE_FILE = os.path.join(ROOT, "mac-questions", "long-context-granite.json")
# load() took ADR 9's file for its default when it was defined, so a new
# RULE_FILE alone would leave the bench asking by the old rule.
bench.load = lambda path=bench.RULE_FILE: theirs(path)

if __name__ == "__main__":
    sys.exit(bench.main(sys.argv[1:]))
