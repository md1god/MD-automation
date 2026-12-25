import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "md1_global_agent"))

from publish import site_record  # noqa: E402

GATE = """
import json, os
spec = json.loads(os.environ["APP_JSON"])
assert "SITES_PAT" not in os.environ
if "للتدوين فقط" not in spec["body_html"]:
    print("handed-over app rejected: sensitive-data app without the visible disclaimer")
else:
    print("PUBLISHED apps/x.html")
"""


class SiteRecordTest(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        site = Path(holder.name)
        (site / "scripts").mkdir()
        (site / "apps").mkdir()
        (site / "scripts" / "add_app.py").write_text(GATE, encoding="utf-8")
        (site / "apps" / "code-sprout.html").write_text("x", encoding="utf-8")
        for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i"]):
            subprocess.run(["git", "-C", str(site), *args], check=True)
        patch = mock.patch.dict(os.environ, {"SITE_DIR": str(site), "SITES_PAT": "secret"})
        patch.start()
        self.addCleanup(patch.stop)

    def test_verdict_adds_record_and_disclaimer_and_hides_tokens(self):
        spec = {"body_html": "<p>x</p>"}
        self.assertEqual(site_record.verdict("app", spec), "")
        self.assertEqual(spec["source_license"], "none-original")
        self.assertGreaterEqual(len(spec["originality_statement"]), 20)
        self.assertTrue(spec["body_html"].endswith(site_record.DISCLAIMER))

    def test_plan_needs_a_published_product(self):
        self.assertTrue(site_record.product_exists("Code Sprout — خطة مشروع كاملة"))
        self.assertFalse(site_record.product_exists("Missing — خطة مشروع كاملة"))


if __name__ == "__main__":
    unittest.main()
