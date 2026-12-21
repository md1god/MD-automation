import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "md1_global_agent"))
import rename_existing as R  # noqa: E402


class RenameExistingTests(unittest.TestCase):
    def test_collect_only_non_brand_names(self):
        site = Path(tempfile.mkdtemp())
        (site / "data").mkdir()
        (site / "pages").mkdir()
        (site / "data/apps.json").write_text(json.dumps({"apps": [
            {"slug": "a-b", "h1": "AB", "description": "d"}, {"slug": "c-d", "h1": "GaugeGrid", "description": "d"}]}), encoding="utf-8")
        (site / "data/tools.json").write_text("[]", encoding="utf-8")
        (site / "pages-registry.json").write_text(json.dumps([
            {"number": 1, "title": "عين حورس"}, {"number": 2, "title": "LitGuard — خطة مشروع كاملة"}]), encoding="utf-8")
        got = R.collect(site, {})
        self.assertEqual([g[0] for g in got], ["apps/a-b", "pages/1"])
        self.assertEqual(R.collect(site, {"apps/a-b": "X", "pages/1": "Y"}), [])


    def test_collect_skips_registry_rows_without_valid_number(self):
        site = Path(tempfile.mkdtemp())
        (site / "data").mkdir()
        (site / "pages").mkdir()
        (site / "data/apps.json").write_text('{"apps": []}', encoding="utf-8")
        (site / "data/tools.json").write_text("[]", encoding="utf-8")
        (site / "pages-registry.json").write_text(json.dumps([
            {"title": "legacy without id"},
            {"number": None, "title": "null id"},
            {"number": "not-a-number", "title": "bad id"},
            None,
            {"number": 7, "title": "عين حورس"},
        ]), encoding="utf-8")
        got = R.collect(site, {})
        self.assertEqual([g[0] for g in got], ["pages/7"])


if __name__ == "__main__":
    unittest.main()
