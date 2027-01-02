import json, pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
class TestOutputs(unittest.TestCase):
    def test_summary(self):
        s = json.loads((ROOT/"outputs/summary.json").read_text())
        self.assertEqual(s["kpi"]["orders"], 39519.0)
        self.assertIn("simulated", s["ab_test_simulated"]["data_nature"].lower())
        self.assertFalse(s["ab_test_simulated"]["decision"]["cancellation_ok"])
if __name__ == "__main__":
    unittest.main()
