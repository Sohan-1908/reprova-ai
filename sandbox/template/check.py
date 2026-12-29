"""Tests the code, then tries it on a small part of the data. This file comes from Reprova."""

import runpy
import sys
import unittest

suite = unittest.defaultTestLoader.loadTestsFromName("tests")
result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(suite)
if not result.wasSuccessful():
    raise SystemExit("The tests failed.")
if result.testsRun == len(result.skipped):
    raise SystemExit("There are no tests.")

print("\nTrial run on a small part of the data", flush=True)
runpy.run_path("main.py", run_name="__main__")
