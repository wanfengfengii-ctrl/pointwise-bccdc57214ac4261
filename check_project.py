"""Run this project's full unittest suite from the repository root.

After the unittest suite passes, the numbered-delivery scenario samples are
executed as well so the verification run actually exercises the numbered flow
from sheet receiving to formal-number lookup. Scenario assertion failures make
the exit code non-zero.
"""
import importlib
import sys
import traceback
import unittest

SCENARIOS = ('samples.numbered_baseline', 'samples.numbered_demo')


def run_scenarios() -> bool:
    successful = True
    for name in SCENARIOS:
        try:
            importlib.import_module(name).main()
        except Exception:
            print(f'SCENARIO {name} FAILED', file=sys.stderr)
            traceback.print_exc()
            successful = False
        else:
            print(f'SCENARIO {name} PASS')
    return successful


def main():
    suite = unittest.defaultTestLoader.discover('tests', top_level_dir='.')
    if suite.countTestCases():
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    else:
        print('No tests discovered in tests/', file=sys.stderr)
        result = unittest.TestResult()
    for status, failed_cases in (
        ('FAIL', (test for test, _ in result.failures)),
        ('ERROR', (test for test, _ in result.errors)),
        ('UNEXPECTED_SUCCESS', result.unexpectedSuccesses),
    ):
        for test in failed_cases:
            print(f'{status} {test.id()}')
    successful = result.testsRun > 0 and result.wasSuccessful()
    print(f'TEST SUMMARY total={result.testsRun} failures={len(result.failures)} '
          f'errors={len(result.errors)} skipped={len(result.skipped)} '
          f'expected_failures={len(result.expectedFailures)} '
          f'unexpected_successes={len(result.unexpectedSuccesses)} '
          f'result={"PASS" if successful else "FAIL"}')
    if not successful:
        return 1
    return 0 if run_scenarios() else 1


if __name__ == '__main__':
    raise SystemExit(main())
