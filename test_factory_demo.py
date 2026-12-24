import json
from pathlib import Path
from subprocess import run as process
import sys
import tempfile
import unittest

from factory_demo import Aggregate, classify, collect_evidence, html_report, parse_cases, run

HERE = Path(__file__).parent
FIXTURE = HERE/"data"/"synthetic.json"

class FactoryDemoTests(unittest.TestCase):
    def setUp(self):
        self.raw = json.loads(FIXTURE.read_text())
        self.cases = parse_cases(self.raw)

    def test_known_fixture_and_all_categories(self):
        result = run(self.cases)
        self.assertEqual(result["summary"]["matches"], 12)
        self.assertEqual(result["summary"]["categories"], {
            "partition_missing": 1, "baseline_insufficient": 2, "volume_drop": 3,
            "null_spike": 2, "mean_shift": 2, "healthy": 2})
        self.assertTrue(result["summary"]["release_ready"])

    def test_reviewer_detects_and_repairs_injected_miss(self):
        result = run(self.cases, inject_fault=True)
        changed = [x for x in result["cases"] if x["review"]["status"] == "revise"]
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["review"]["proposed"], "healthy")
        self.assertEqual(changed[0]["category"], "partition_missing")
        self.assertTrue(result["summary"]["release_ready"])

    def test_known_label_gate_is_distinct_from_reviewer_agreement(self):
        case_id, hist, sample, _ = self.cases[0]
        bad = run([(case_id, hist, sample, "healthy")])
        self.assertTrue(bad["cases"][0]["accepted"])
        self.assertFalse(bad["summary"]["release_ready"])

    def test_zero_rows_is_not_an_absent_partition(self):
        history = [Aggregate(100, 1, 0.5)] * 4
        self.assertEqual(classify(collect_evidence(history,None)), "partition_missing")
        self.assertEqual(classify(collect_evidence(history,Aggregate(0,0,None))), "volume_drop")

    def test_exact_row_ratio_is_not_a_drop(self):
        history = [Aggregate(100, 0, 0.5)] * 3
        self.assertEqual(classify(collect_evidence(history,Aggregate(60,0,0.5))), "healthy")

    def test_invalid_fixtures_fail_closed(self):
        invalid_counts = [{"rows": True, "nulls":0, "mean":0}, {"rows":1,"nulls":2,"mean":0},
                          {"rows":1,"nulls":0,"mean":float("inf")},{"rows":1,"nulls":1,"mean":0},
                          {"rows":1,"nulls":0,"mean":None}]
        for record in invalid_counts:
            with self.subTest(record=record), self.assertRaises(ValueError):
                Aggregate.from_record(record)
        with self.assertRaises(ValueError):
            parse_cases({"synthetic":False,"cases":self.raw["cases"]})
        with self.assertRaises(ValueError):
            parse_cases({"synthetic":True,"cases":[self.raw["cases"][0]] * 2})

    def test_report_escapes_case_labels(self):
        _, hist, sample, expected = self.cases[0]
        report = html_report(run([("<script>bad</script>",hist,sample,expected)]))
        self.assertNotIn("<script>bad</script>",report)
        self.assertIn("&lt;script&gt;bad&lt;/script&gt;",report)

    def test_repeated_results_are_deterministic(self):
        self.assertEqual(run(self.cases,True),run(self.cases,True))

    def test_cli_writes_both_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, page = Path(tmp)/"benchmark.json",Path(tmp)/"report.html"
            res = process([sys.executable,"-B",str(HERE/"factory_demo.py"),"--inject-fault","--json",str(out),"--html",str(page)],capture_output=True,text=True)
            self.assertEqual(res.returncode,0,res.stderr)
            self.assertEqual(json.loads(out.read_text())["summary"]["review_revisions"], 1)
            self.assertIn("Fixture matches",page.read_text())

if __name__ == "__main__":
    unittest.main()
