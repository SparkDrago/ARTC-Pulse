"""Pre-retirement seven-qualifier fixture for algorithm tests.

Many allocation, podium and roster tests use Hend Georgy as an ordinary sample
agent. Production retires her (see test_zoho_recipients.py); these tests keep
exercising the generic algorithms with the original full cohort.
"""
import sys
from unittest.mock import patch
import rosters

COHORT = list(rosters.QUALIFIERS)


def full_cohort(case):
    patches = [patch.object(rosters, 'RETIRED', {}), patch.object(rosters, 'ACTIVE_QUALIFIERS', COHORT)]
    for name, module in list(sys.modules.items()):
        agents = getattr(module, 'AGENTS', None)
        if module is not rosters and isinstance(agents, list) and agents and all(isinstance(a, str) for a in agents) and set(agents) < set(COHORT):
            patches.append(patch.object(module, 'AGENTS', COHORT))
    for p in patches:
        p.start(); case.addCleanup(p.stop)
