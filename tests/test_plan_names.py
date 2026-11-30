import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "md1_global_agent"))
from publish import mdm1_page, naming  # noqa: E402

PLAN = "# خطة\n" + ("نص الخطة الكافي للنشر على الموقع. " * 120) + "\nالاسم المقترح: {name}\nالجملة التسويقية: عبارة قصيرة عن الفكرة\n"


class PlanNameTests(unittest.TestCase):
    def test_arabic_brand_name_rejected(self):
        with self.assertRaises(mdm1_page.PageRejected):
            mdm1_page.build_payload(PLAN.format(name="سِياق"), "x1", [])

    def test_english_name_accepted(self):
        p = mdm1_page.build_payload(PLAN.format(name="LeadPulse"), "x2", [])
        self.assertTrue(p["title"].startswith("LeadPulse"))

    def test_expansion(self):
        self.assertEqual(naming.expansion("gaugegrid-pattern-studio"), "Gaugegrid Pattern Studio")
        self.assertEqual(naming.expansion("age-calculator-for-the-web"), "Age Calculator Web")


if __name__ == "__main__":
    unittest.main()
