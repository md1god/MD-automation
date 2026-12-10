"""Regression: apps whose JS was cut off by the output limit (Scout report 2026-12-04: 'Unexpected end of input')."""
import sys
from pathlib import Path

AGENT = Path(__file__).resolve().parents[1] / "md1_global_agent"
sys.path.insert(0, str(AGENT))

import pytest                                   # noqa: E402
from builder import planner                     # noqa: E402
from publish import js_repair                   # noqa: E402


class _Resp:
    ok = True
    status_code = 200

    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


def _openai(text, finish):
    return _Resp({"choices": [{"message": {"content": text}, "finish_reason": finish}]})


def test_cut_off_answer_fails_over_instead_of_being_returned(monkeypatch):
    monkeypatch.setattr(planner.requests, "post", lambda *a, **k: _openai("const diff", "length"))
    with pytest.raises(RuntimeError, match="cut off"):
        planner._call_http("groq", "m", "p", "key")


def test_complete_answer_is_returned_and_limit_is_sent(monkeypatch):
    sent = {}

    def post(url, headers=None, json=None, timeout=None):
        sent.update(json)
        return _openai("done", "stop")

    monkeypatch.setattr(planner.requests, "post", post)
    assert planner._call_http("groq", "m", "p", "key", max_tokens=8000) == "done"
    assert sent["max_tokens"] == 8000


def test_config_limit_reaches_the_http_call(monkeypatch):
    planner.reset_health()
    seen = {}
    monkeypatch.setattr(planner, "_call_http", lambda *a, **k: seen.update(k) or "ok")
    monkeypatch.setattr(planner, "_models_for", lambda n, llm, key: ["g"])
    monkeypatch.setenv("GROQ_API_KEY", "x")
    assert planner.complete("p", {"providers": ["groq"], "max_tokens": 8000}) == "ok"
    assert seen["max_tokens"] == 8000
    planner.reset_health()


@pytest.mark.parametrize("err", [
    "SyntaxError: Missing initializer in const declaration",
    "SyntaxError: Unexpected end of input",
])
def test_cut_off_errors_are_recognised(err):
    assert js_repair.is_cut_off(err)


def test_real_syntax_errors_are_not_called_cut_off():
    assert not js_repair.is_cut_off("SyntaxError: Invalid or unexpected token")


def test_cut_off_js_gets_a_shrink_hint(monkeypatch):
    monkeypatch.setattr(js_repair, "_node_check", lambda js: (False, "SyntaxError: Unexpected end of input"))
    msg = js_repair.check_and_repair({"script_js": "function f() {\n  let result"})
    assert msg.startswith("js syntax error") and "CUT OFF" in msg and "SMALLER" in msg
