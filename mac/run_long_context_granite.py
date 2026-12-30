#!/usr/bin/env python3
"""mac/run_long_context_granite.py PLAN.json OUT - one series of the question on
a long context asked of a second model (ADR 11) on the Mac.

It is mac/run_long_context.py, unchanged, with this question's rules, check and
bench in place of ADR 9's. Its trial runs by this file and is keyed by all that
ADR 9's trial is keyed by and by this question's own files, so neither
question's trial stands for the other's. A plan of another rule is refused.
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("run_long_context", os.path.join(ROOT, "mac", "run_long_context.py"))
lr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lr)

lr.RULES = ("mac-questions/long-context-granite.json", "mac-questions/long-context-granite-trial.json")
lr.CHECK = ("scripts", "long_context_granite.py")
lr.BENCH = ("mac-questions", "long_context_granite_bench.py")
lr.TRIAL_CODE = lr.TRIAL_CODE + (("mac", "run_long_context_granite.py"), lr.CHECK, lr.BENCH, ("mac-questions", "long-context-granite.json"))
# trial_refused starts the trial with the file its module names as its own.
lr.__file__, lr.__doc__ = os.path.abspath(__file__), __doc__

if __name__ == "__main__":
    sys.exit(lr.main(sys.argv[1:]))
