import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "md1_global_agent"))
from publish import idea_source as s, tool_page


class L:
    def __init__(self, known=()): self.k = set(known)
    def is_known(self, i): return i in self.k


def test_validation_rejects_regional_and_duplicates():
    good = {"slug": "csv-to-json-converter", "idea": "محول ملفات CSV إلى JSON داخل المتصفح مع معاينة الجدول وتنزيل الناتج بنقرة واحدة"}
    assert s.valid_idea(good, set())
    assert not s.valid_idea(good, {"csv-to-json-converter"})
    assert not s.valid_idea({"slug": "zakat-tool", "idea": "حاسبة زكاة المال بالتفصيل مع النصاب وتواريخ الحول للمستخدم"}, set())
    assert not s.valid_idea({"slug": "Bad Slug", "idea": "x" * 60}, set())
    assert not s.valid_idea({"slug": "short-one", "idea": "قصير"}, set())


def test_refill_and_pick(monkeypatch=None):
    tmp = Path(tempfile.mkdtemp()) / "q.json"
    s.QUEUE = tmp
    s.gather_signals = lambda limit=40: ["Is there a tool to merge PDFs offline? %d" % i for i in range(10)]
    ans = json.dumps({"ideas": [
        {"slug": "pdf-page-reorder-tool", "idea": "ترتيب صفحات ملف PDF وحذفها وتدويرها داخل المتصفح ثم حفظ الملف الجديد بدون رفعه لأي خادم"},
        {"slug": "ramadan-timer", "idea": "عداد رمضان للمسلمين مع مواقيت الصلاة اليومية المحلية والتنبيهات"},
        {"slug": "json-diff-viewer", "idea": "مقارنة ملفين JSON وإبراز الحقول المضافة والمحذوفة والمتغيرة بالألوان مع تصدير التقرير"},
    ]})
    tool_page.IDEAS = []
    got = tool_page.pick_idea(L(), {}, None) if False else None
    n = s.refill(lambda p, llm, deadline=None: ans, {}, set())
    assert n == 2
    tool_page.complete = lambda p, llm, deadline=None: ans
    pick = tool_page.pick_idea(L({"tool:pdf-page-reorder-tool"}), None)
    assert pick[0] == "json-diff-viewer"
    assert tool_page.pick_idea(L({"tool:pdf-page-reorder-tool", "tool:json-diff-viewer"}), None) is None


def test_no_signals_means_no_refill():
    s.gather_signals = lambda limit=40: ["one"]
    assert s.refill(lambda *a, **k: "{}", {}, set()) == 0
