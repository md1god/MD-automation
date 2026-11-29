import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "md1_global_agent"))
from publish import idea_source as s, tool_page


class L:
    def __init__(self, known=()): self.k = set(known)
    def is_known(self, i): return i in self.k


def fresh_queue():
    s.QUEUE = Path(tempfile.mkdtemp()) / "q.json"


def test_validation_accepts_everyone_and_rejects_bad_shape():
    ok = lambda slug, cat="money": {"slug": slug, "category": cat, "idea": "وصف أداة مفيدة للجميع يشرح المدخلات والنتيجة والميزات الأساسية بوضوح"}
    assert s.valid_idea(ok("kids-chore-chart", "family-kids"), set())[2] == "family-kids"
    assert s.valid_idea(ok("prayer-times-planner"), set())          # no religion/country exclusion any more
    assert s.valid_idea(ok("bad-category", "nonsense"), set())[2] == "other"
    assert not s.valid_idea(ok("kids-chore-chart"), {"kids-chore-chart"})
    assert not s.valid_idea({"slug": "Bad Slug", "idea": "x" * 60}, set())
    assert not s.valid_idea({"slug": "short-one", "idea": "قصير"}, set())


def test_refill_then_round_robin_categories():
    fresh_queue()
    s.gather_signals = lambda limit=60: ["How do I split rent fairly %d?" % i for i in range(10)]
    mk = lambda slug, cat: {"slug": slug, "category": cat, "idea": "وصف أداة مفيدة للجميع يشرح المدخلات والنتيجة والميزات الأساسية بوضوح"}
    ans = json.dumps({"ideas": [mk("rent-split-tool", "money"), mk("budget-split-tool", "money"), mk("kids-reward-chart", "family-kids"), mk("job-interview-timer", "work-career")]})
    old_ideas, old_complete = tool_page.IDEAS, tool_page.complete
    tool_page.IDEAS = []
    tool_page.complete = lambda p, llm, deadline=None: ans
    assert s.refill(lambda p, llm, deadline=None: ans, {}, set()) == 4
    known = set()
    order = []
    for _ in range(4):
        pick = tool_page.pick_idea(L(known), None)
        order.append(pick[0]); known.add("tool:" + pick[0])
    assert order[0] == "rent-split-tool" and order[1] == "kids-reward-chart" and order[2] == "job-interview-timer"   # money, family, work before the 2nd money
    assert order[3] == "budget-split-tool"
    assert tool_page.pick_idea(L(known), None) is None
    tool_page.IDEAS, tool_page.complete = old_ideas, old_complete


def test_no_signals_means_no_refill():
    fresh_queue()
    s.gather_signals = lambda limit=60: ["one"]
    assert s.refill(lambda *a, **k: "{}", {}, set()) == 0
