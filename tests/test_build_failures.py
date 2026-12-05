"""Regressions from the Scout reports of 2026-12-03..05."""
import sys
from pathlib import Path

AGENT = Path(__file__).resolve().parents[1] / "md1_global_agent"
sys.path.insert(0, str(AGENT))

from builder import planner                      # noqa: E402
from publish import app_page, naming, tool_page  # noqa: E402


def test_cli_timeout_gives_the_next_provider_a_turn(monkeypatch):
    planner.reset_health()
    calls = []

    def cli(model, prompt, timeout=240):
        calls.append(model)
        raise RuntimeError("cli timeout after 240s")

    monkeypatch.setattr(planner, "_call_cli", cli)
    monkeypatch.setattr(planner, "_call_http", lambda *a, **k: calls.append("groq") or "ok")
    monkeypatch.setattr(planner, "_models_for", lambda n, llm, key: ["a", "b"] if n == "opencode_cli" else ["g"])
    monkeypatch.setenv("GROQ_API_KEY", "x")
    assert planner.complete("p", {"providers": ["opencode_cli", "groq"]}) == "ok"
    assert calls == ["a", "groq"]
    planner.reset_health()


def test_faq_formats_are_all_read():
    for text in ("Q: a?\nA: b\nQ: c?\nA: d", "**Q1:** a?\n**A1:** b\n\n**Q2:** c?\n**A2:** d",
                 "1. Q: a?\n   A: b\n2. Q: c?\n   A: d", "س: a?\nج: b\nس: c?\nج: d"):
        assert app_page.parse_faq(text) == [{"q": "a?", "a": "b"}, {"q": "c?", "a": "d"}], text


def test_missing_faq_is_requested_alone(monkeypatch):
    monkeypatch.setattr(app_page, "complete", lambda *a: "Q: 1\nA: x\nQ: 2\nA: y\nQ: 3\nA: z")
    spec = {"title": "t", "description": "d", "body_html": "<p>b</p>", "script_js": "1", "faq": []}
    app_page.repair_faq(spec, {})
    assert len(spec["faq"]) == 3


def test_language_label_filler_is_removed():
    spec = {"title": "أداة عربية للفواتير", "h1": "IG", "description": "تعمل هذه الأداة العربية بسرعة",
            "body_html": "<p>اكتب النص بالعربية هنا</p>", "faq": [{"q": "التطبيق العربي؟", "a": "نعم"}]}
    app_page.strip_lang_label(spec)
    assert not app_page.lang_label_problem(spec)
    assert spec["description"] == "تعمل هذه الأداة بسرعة"


def test_country_names_are_untouched():
    spec = {"title": "t", "body_html": "المملكة العربية السعودية", "faq": []}
    app_page.strip_lang_label(spec)
    assert spec["body_html"] == "المملكة العربية السعودية"


def test_live_tool_is_not_picked_again(monkeypatch):
    from publish import idea_source
    monkeypatch.setattr(tool_page, "IDEAS", [])
    monkeypatch.setattr(naming, "existing_slugs", lambda: {"api-contract-diff-checker"})
    monkeypatch.setattr(idea_source, "load_queue", lambda: [("api-contract-diff-checker", "x")])
    monkeypatch.setattr(idea_source, "pick_diverse", lambda known: None if known("api-contract-diff-checker") else ("api-contract-diff-checker", "x"))

    class L:
        def is_known(self, k): return False

    assert tool_page.pick_idea(L()) is None


def test_cli_timeout_returns_even_when_a_helper_keeps_the_pipe_open(tmp_path):
    import subprocess
    import time
    import pytest
    start = time.time()
    with pytest.raises(subprocess.TimeoutExpired):
        planner._run_group(["sh", "-c", "sleep 60 & sleep 60"], 1, str(tmp_path))
    assert time.time() - start < 10
