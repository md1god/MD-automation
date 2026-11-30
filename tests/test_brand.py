import json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "md1_global_agent"))
from publish import brand  # noqa: E402


class BrandTests(unittest.TestCase):
    def test_problem(self):
        self.assertEqual(brand.problem("GaugeGrid"), "")
        self.assertEqual(brand.problem("Fax Cleaner"), "")
        self.assertTrue(brand.problem("سِياق"))
        self.assertTrue(brand.problem("gauge"))
        self.assertTrue(brand.problem("Tool"))
        self.assertTrue(brand.problem("One Two Three"))
        self.assertTrue(brand.problem("Mizan"))
        self.assertTrue(brand.problem("GaugeGrid", {"gaugegrid"}))

    def test_fallback_is_valid_and_unique(self):
        a = brand.fallback("pdf-page-organizer")
        self.assertEqual(brand.problem(a), "")
        b = brand.fallback("pdf-page-organizer", {a})
        self.assertNotEqual(a.lower(), b.lower())

    def test_review_replaces_bad_proposal_and_names_are_unique(self):
        calls = []

        def complete(prompt, llm=None, deadline=None):
            calls.append(prompt)
            if prompt.startswith("You name"):
                return json.dumps({"a-b": "GaugeGrid", "c-d": "GaugeGrid"})
            return json.dumps({"a-b": "ok", "c-d": "OtherName"})

        out = brand.names_for([{"slug": "a-b", "text": "x"}, {"slug": "c-d", "text": "y"}], set(), complete)
        self.assertEqual(len(calls), 2)
        self.assertEqual(out, {"a-b": "GaugeGrid", "c-d": "OtherName"})

    def test_llm_down_uses_fallback(self):
        def down(*a, **k):
            raise RuntimeError("x")

        out = brand.names_for([{"slug": "image-text-extractor", "text": "x"}], {"Taken"}, down)
        self.assertEqual(brand.problem(out["image-text-extractor"]), "")


if __name__ == "__main__":
    unittest.main()
