"""Every COQL statement Pulse sends obeys Zoho's rule: at most two conditions per bracket."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from test_pilot import TestDirectory
import crm
import fair_play
import zoho_config

FIELDS = [{'api_name': 'Created_Date', 'data_type': 'date'}, {'api_name': 'Lead_Status', 'data_type': 'picklist'},
          {'api_name': 'No_Answer', 'data_type': 'text'}, {'api_name': 'Brand', 'data_type': 'picklist'}, {'api_name': 'Owner', 'data_type': 'ownerlookup'}]


def violations(statement):
    """Return brackets that join more than two conditions with and/or (Zoho answers HTTP 400)."""
    where = statement.split(' where ', 1)[1]
    where = re.split(r' (?:group by|order by) ', where)[0]
    where = re.sub(r"'(?:\\.|[^'\\])*'", "''", where)          # drop string literals
    where = re.sub(r'\b(?:not )?in \([^()]*\)', 'in L', where)  # value lists are not conditions
    depth, counts, bad = 0, {0: 0}, []
    for token in re.findall(r'\(|\)|\band\b|\bor\b', where):
        if token == '(':depth += 1; counts[depth] = 0
        elif token == ')':
            if counts[depth] > 1:bad.append(depth)
            depth -= 1
        else:counts[depth] += 1
    if counts[0] > 1:bad.append(0)
    return bad


class CoqlSyntaxTests(unittest.TestCase):
    def setUp(self):
        folder = TestDirectory(); self.addCleanup(folder.cleanup); self.root = Path(folder.name)

    def check(self, statement):
        self.assertEqual(violations(statement), [], statement)

    def test_checker_detects_flat_three_way_conditions(self):
        self.assertTrue(violations("select id from Leads where (a = 1 and b = 2 and c = 3)"))
        self.assertFalse(violations("select id from Leads where ((a = 1 and b = 2) and c in ('x and y', 'z'))"))

    def test_default_and_custom_filters_produce_valid_queries(self):
        custom = {'version': 2, 'sections': {
            'pending': [{'field': 'Brand', 'operator': 'in', 'value': ['Suzuki', 'Citroen']}, {'field': 'No_Answer', 'operator': 'is_empty', 'value': None},
                        {'field': 'Created_Date', 'operator': 'greater_than', 'value': '2026-07-18'}, {'field': 'Lead_Status', 'operator': 'not_equals', 'value': 'Closed and done'}],
            'overdue': [{'field': 'No_Answer', 'operator': 'is_not_empty', 'value': None}]}}
        for filters in (None, custom):
            if filters:fair_play.configure(self.root, {'zoho_filters': filters, '_zoho_fields': FIELDS})
            for statement in crm.queries(root=self.root, fields=FIELDS).values():self.check(statement)
            self.check(fair_play.query(root=self.root, fields=FIELDS))
            self.check(fair_play.query(after='1000', root=self.root, fields=FIELDS))
            self.check(fair_play.query(ids=['1', '2'], root=self.root, fields=FIELDS))

    def test_legacy_queries_stay_valid(self):
        for statement in crm.queries().values():self.check(statement)
        self.check(fair_play.query()); self.check(fair_play.query(after='5')); self.check(fair_play.query(ids=['7']))


if __name__ == '__main__':
    unittest.main()
