import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

AGENT = Path(__file__).resolve().parents[1] / "md1_global_agent"
sys.path.insert(0, str(AGENT))

from memory.ledger import Ledger, key_for, public_id          # noqa: E402
import privacy                                                 # noqa: E402
from publish import mdm1_page, translate                      # noqa: E402
from notify import telegram                                    # noqa: E402
from agent import _unique_new                                  # noqa: E402

REPO = {"full_name": "acme-labs/super-tracker", "url": "https://github.com/acme-labs/super-tracker",
        "category": "productivity", "description": "d", "stars": 500}
PLAN = ("1) الجمهور المستهدف\nالمستقلون الذين يحتاجون تتبع الوقت وإصدار فواتير بسهولة. " * 40 +
        "\n7) الاسم المقترح والجملة التسويقية\nالاسم المقترح: DayPlan\nالجملة التسويقية: خطط يومك وحوّل ساعاتك إلى فاتورة\n"
        "هذا الملف مبني على super-tracker من acme-labs https://github.com/acme-labs/super-tracker")


os.environ["STATS_FORCE"] = "0"   # tests must not depend on the wall-clock hour


class LedgerTests(unittest.TestCase):
    def test_two_levels_and_no_names_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.json"
            lg = Ledger(path)
            self.assertFalse(lg.is_known("Foo/Bar"))
            lg.mark_examined("Foo/Bar")
            lg.mark_published("Other/Thing", "https://mdm1.org/pages/1.html")
            lg.save()
            again = Ledger(path)
            self.assertTrue(again.is_examined("foo/bar"))        # case-insensitive
            self.assertTrue(again.is_published("Other/Thing"))
            self.assertTrue(again.is_known("Other/Thing"))
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("Foo", raw)
            self.assertNotIn("Bar", raw)
            self.assertNotIn("Thing", raw)

    def test_unique_new_filters_known_and_duplicates(self):
        lg = Ledger(Path(tempfile.mkdtemp()) / "l.json")
        lg.mark_examined("seen/one")
        repos = [{"full_name": "seen/one"}, {"full_name": "new/two"}, {"full_name": "NEW/two"}]
        self.assertEqual([r["full_name"] for r in _unique_new(repos, lg)], ["new/two"])

    def test_legacy_import(self):
        lg = Ledger(Path(tempfile.mkdtemp()) / "l.json")
        self.assertEqual(lg.import_legacy_names(["a/b", "c/d"]), 2)
        self.assertTrue(lg.is_known("A/B"))


class PrivacyAndPayloadTests(unittest.TestCase):
    def test_source_identity_is_removed_and_page_passes_gate(self):
        terms = privacy.identity_terms(REPO)
        payload = mdm1_page.build_payload(PLAN, public_id(REPO["full_name"]), terms, key_for(REPO["full_name"]))
        whole = payload["title"] + payload["description"] + payload["body"]
        self.assertEqual(privacy.leaks(whole, terms), [])
        self.assertIn("DayPlan", payload["title"])

    def test_gate_rejects_leak_short_and_non_arabic(self):
        terms = privacy.identity_terms(REPO)
        ok = mdm1_page.build_payload(PLAN, "abc", terms)
        bad = dict(ok, body=ok["body"] + " super-tracker")
        self.assertFalse(mdm1_page.quality_gate(bad, terms)[0])
        self.assertFalse(mdm1_page.quality_gate(dict(ok, body="قصير"), terms)[0])
        self.assertFalse(mdm1_page.quality_gate(dict(ok, title="English", description="English only", body="x " * 1600), terms)[0])
        with self.assertRaises(mdm1_page.PageRejected):
            mdm1_page.build_payload("قصير", "abc", terms)

    def test_telegram_report_has_no_source_names_and_reports_publish(self):
        opp = [{"repo": REPO, "analysis": {"score": 90}, "mode": "rebuild_original"}]
        text = telegram.daily_report({"dry_run": False}, opp, {"total": 5}, "abc", "opencode_cli/x", None,
                                     {"state": "published", "url": "https://mdm1.org/pages/90.html", "reason": ""},
                                     {"title": "ساعاتي", "languages": ["ar", "en", "es"]}, True)
        self.assertNotIn("super-tracker", text)
        self.assertNotIn("acme-labs", text)
        self.assertIn("تم النشر فعليًا", text)
        self.assertIn("https://mdm1.org/pages/90.html", text)
        failed = telegram.daily_report({"dry_run": False}, opp, {"total": 5}, "abc", "m", None,
                                       {"state": "failed", "url": "", "reason": "SITES_PAT منتهي"}, None, False)
        self.assertIn("النشر لم يتم", failed)
        self.assertNotIn("تم النشر فعليًا", failed)

    def test_promo_is_bilingual_and_has_link(self):
        payload = {"title": "ساعاتي — خطة", "description": "وصف", "translations": {"en": {"title": "Hours", "description": "Plan"}}}
        text = telegram.promo_text(payload, "https://mdm1.org/pages/90.html", ["ar", "en"])
        self.assertIn("Hours", text)
        self.assertIn("https://mdm1.org/pages/90.html", text)


class TranslateTests(unittest.TestCase):
    ANSWER = "TITLE: Hours — project under study\nDESCRIPTION: Plan your day\nBODY:\n" + "Freelancers need simple time tracking. " * 20

    def test_parse_and_gate(self):
        terms = privacy.identity_terms(REPO)
        item = translate.parse(self.ANSWER)
        self.assertIsNotNone(item)
        self.assertTrue(translate.gate(item, "س" * 1000, terms)[0])
        leaked = dict(item, body=item["body"] + " built on super-tracker")
        self.assertFalse(translate.gate(leaked, "س" * 1000, terms)[0])
        arabic = dict(item, body="هذا نص عربي لم يترجم " * 40)
        self.assertFalse(translate.gate(arabic, "س" * 1000, terms)[0])
        self.assertIsNone(translate.parse("no markers here"))

    def test_translate_all_skips_failures(self):
        calls = []

        def fake(prompt, llm=None, deadline=None):
            calls.append(prompt)
            if "French" in prompt:
                raise RuntimeError("model down")
            return self.ANSWER
        original = translate.complete
        translate.complete = fake
        try:
            payload = {"title": "ساعاتي", "description": "وصف", "body": "نص عربي طويل " * 100}
            out = translate.translate_all(payload, privacy.identity_terms(REPO), {}, ["en", "fr", "de"], budget=60)
        finally:
            translate.complete = original
        self.assertEqual(sorted(out), ["de", "en"])



class ToolBuilderTests(unittest.TestCase):
    GOOD = {"slug": "x", "title": "حاسبة", "h1": "حاسبة", "description": "وصف",
            "body_html": "<p>" + "نص مفيد جدا " * 60 + '</p><input id="a"><button id="go">احسب</button><div class="out" id="out"></div>',
            "script_js": "document.getElementById('go').onclick=function(){};",
            "faq": [{"q": "س", "a": "ج"}] * 3}

    def test_check_accepts_good_and_rejects_unsafe(self):
        from publish import tool_page
        self.assertEqual(tool_page.check(dict(self.GOOD)), "")
        self.assertIn("unsafe js", tool_page.check(dict(self.GOOD, script_js="fetch('/x')")))
        self.assertIn("unsafe html", tool_page.check(dict(self.GOOD, body_html=self.GOOD["body_html"] + "<script>1</script>")))
        self.assertIn("faq", tool_page.check(dict(self.GOOD, faq=[])))

    def test_build_retries_with_feedback_and_pick_skips_done(self):
        from publish import tool_page
        answers = iter(["not json", json.dumps(dict(self.GOOD, script_js="eval('1')")), json.dumps(self.GOOD)])
        prompts = []
        orig = tool_page.complete
        def fake(prompt, llm=None, deadline=None):
            prompts.append(prompt)
            return next(answers)
        fake.used = "m"
        tool_page.complete = fake
        orig_brand = tool_page.brand.chosen
        tool_page.brand.chosen = lambda *a, **k: "AgeCalc"
        try:
            spec, provider, why = tool_page.build({}, "age-calculator", "idea")
        finally:
            tool_page.complete = orig
            tool_page.brand.chosen = orig_brand
        self.assertEqual((spec["slug"], why), ("age-calculator", ""))
        self.assertIn("rejected", prompts[-1])
        lg = Ledger(Path(tempfile.mkdtemp()) / "l.json")
        first = tool_page.pick_idea(lg)[0]
        lg.mark_examined("tool:" + first)
        self.assertNotEqual(tool_page.pick_idea(lg)[0], first)


class AppBuilderTests(unittest.TestCase):
    ANSWER = ("TITLE: محول صور\nH1: محول الصور\nDESCRIPTION: وصف مختصر\n===BODY===\n<p>" + "نص عن التطبيق وكيفية استخدامه. " * 30 +
              '</p><input id="f" type="file"><button id="go">حوّل</button>\n===CSS===\n.app #go{margin:0}\n===JS===\n'
              "document.getElementById('go').onclick=function(){};\n===FAQ===\nQ: س1\nA: ج1\nQ: س2\nA: ج2\nQ: س3\nA: ج3\n")

    def test_extract_and_check(self):
        from publish import app_page
        spec = app_page._extract("هذا التطبيق:\n```\n" + self.ANSWER + "\n```", "image-tool")
        self.assertEqual((spec["slug"], spec["h1"], len(spec["faq"])), ("image-tool", "محول الصور", 3))
        self.assertEqual(app_page.check(spec), "")
        self.assertIn("unsafe js", app_page.check(dict(spec, script_js="fetch('/a')")))
        self.assertIn("unsafe html", app_page.check(dict(spec, body_html=spec["body_html"] + "<script>1</script>")))
        self.assertIn("unsafe css", app_page.check(dict(spec, css="@import 'x';")))
        self.assertIn("syntax", app_page.check(dict(spec, script_js="var = ;")))
        # must agree with the site's final gate (MDM1.org scripts/add_app.py)
        self.assertEqual(app_page.check(dict(spec, script_js="document.getElementById('a').addEventListener('click', function () {});")), "")
        for bad in ("localStorage.setItem('a','1')", "const f = new Function('return 1')", "window['x']=1", "navigator.clipboard.writeText('a')"):
            self.assertIn("unsafe js", app_page.check(dict(spec, script_js=bad)), bad)
        self.assertIn("unsafe html", app_page.check(dict(spec, body_html=spec["body_html"] + '<img src="a.png">')))
        self.assertIn("unsafe html", app_page.check(dict(spec, body_html=spec["body_html"] + '<a href="https://x.y">x</a>')))
        self.assertIn("faq", app_page.check(dict(spec, faq=[])))

    def test_idea_from_opportunity_never_leaks_and_can_skip(self):
        from publish import app_page
        opp = {"repo": {"full_name": "acme-labs/super-tracker", "category": "x", "description": "d"}}
        terms = privacy.identity_terms(REPO)
        orig = app_page.complete
        orig_existing_slugs = app_page.naming.existing_slugs
        try:
            app_page.naming.existing_slugs = lambda: set()
            for answer, expect in (("SKIP", None), ("SLUG: time-tracker\nIDEA: تطبيق لتتبع الوقت", ("time-tracker", "تطبيق لتتبع الوقت")),
                                   ("SLUG: time-tracker\nIDEA: نسخة من super-tracker", None)):
                app_page.complete = lambda *a, **k: answer
                self.assertEqual(app_page.idea_from_opportunity({}, opp, terms), expect)
        finally:
            app_page.complete = orig
            app_page.naming.existing_slugs = orig_existing_slugs

    def test_social_skips_without_secrets(self):
        import os
        from notify import social
        for k in ("BSKY_HANDLE", "BSKY_APP_PASSWORD", "MASTODON_BASE_URL", "MASTODON_ACCESS_TOKEN"):
            os.environ.pop(k, None)
        self.assertEqual(social.announce("x", "https://mdm1.org/a"), [])


class PrivateDeliveryTests(unittest.TestCase):
    def _run_main_paused(self, private_ok):
        import main
        sent = {}
        main.Ledger = lambda: Ledger(Path(tempfile.mkdtemp()) / "l.json")
        opp = {"repo": REPO, "analysis": {"score": 99.0}, "mode": "rebuild_original", "builder": {}}
        main.run = lambda config, ledger: ([opp], {"total": 1, "advice": "x"})
        main.make_plan = lambda o, llm=None: PLAN
        main.make_plan.used = "m"
        main.migrate_legacy = lambda l: None
        main.telegram.send_private = lambda t: private_ok
        main.telegram.send = lambda text, channel="": (False if text.startswith("📝") and not private_ok else (sent.__setitem__("report", text) or True))
        saved = {}
        orig_save = Ledger.save
        Ledger.save = lambda self: saved.__setitem__("ledger", self)
        orig_open = open
        import yaml
        cfg = yaml.safe_load(orig_open(AGENT / "config.yaml", encoding="utf-8"))
        cfg["publish_pages"] = False
        cfg["publish_tools"] = False
        cfg["publish_apps"] = False
        cwd = os.getcwd()
        os.chdir(AGENT)
        try:
            main.yaml.safe_load = lambda f: cfg
            main.main()
        finally:
            os.chdir(cwd)
            Ledger.save = orig_save
        return sent["report"], saved["ledger"]

    def test_unsent_plan_is_explained_and_retried(self):
        report, ledger = self._run_main_paused(private_ok=False)
        self.assertIn("لم تصلك", report)
        self.assertIn("OWNER_CHAT_ID", report)
        self.assertFalse(ledger.is_examined(REPO["full_name"]))     # retried next run

    def test_sent_plan_is_marked_examined(self):
        report, ledger = self._run_main_paused(private_ok=True)
        self.assertIn("النشر على الموقع متوقف", report)
        self.assertTrue(ledger.is_examined(REPO["full_name"]))

    def test_owner_chat_id_rejects_channel_ids(self):
        os.environ["BOT_TOKEN"] = "123:abc"
        os.environ["OWNER_CHAT_ID"] = "-1001234567890"
        posts = []
        orig = (telegram._post, telegram._discover_chat, telegram.chat_is_private)
        telegram._post = lambda t, c, x: posts.append(c) or (True, "")
        telegram._discover_chat = lambda t: (None, "none")
        telegram.chat_is_private = lambda t, c: False
        try:
            self.assertFalse(telegram.send_private("x"))
            os.environ["OWNER_CHAT_ID"] = "555"
            self.assertTrue(telegram.send_private("x"))
        finally:
            telegram._post, telegram._discover_chat, telegram.chat_is_private = orig
            os.environ.pop("OWNER_CHAT_ID"); os.environ.pop("BOT_TOKEN")
        self.assertEqual(posts, ["555"])


if __name__ == "__main__":
    unittest.main()
