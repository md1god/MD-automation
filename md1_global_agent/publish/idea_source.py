"""Demand-driven idea queue for new free tools (replaces the old hard-coded, region-specific list).

Signals (free, no key): real questions people post today - Hacker News "Ask HN: is there a tool..." and the
Stack Exchange "webapps"/"superuser" hot questions. The model turns them into buildable, GLOBAL, single-page
tool ideas. Nothing is invented as a statistic: signals are only inspiration, and each idea is validated and
de-duplicated before it enters memory/tool_ideas.json, which pick_idea() drains.
"""
import json
import re
import time
from pathlib import Path

import requests

QUEUE = Path(__file__).resolve().parent.parent / "memory" / "tool_ideas.json"
HN_QUERIES = ["is there a tool", "is there a website that", "i wish there was an app", "looking for a simple tool"]
SE_SITES = ["webapps", "superuser"]
# Global products only: nothing tied to one religion, country or language community.
BLOCKED = re.compile(r"إسلام|هجري|زكاة|زكاه|مواريث|ميراث|قبلة|صلاة|الصلوات|صيام|رمضان|عيد|حج|عمرة|شرعي|ذهب|الريال|الجنيه|الدرهم|السعود|مصر|الإمارات|ramadan|islam|hijri|zakat|halal|qibla|prayer", re.I)
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+){1,5}$")

PROMPT = """You are a product researcher for a free multi-language web-tools site (every page is translated for visitors worldwide).
Real questions people asked recently (inspiration only, do not copy names):
{signals}

Already built or queued (do NOT repeat or rephrase these): {existing}

Propose {n} NEW tool ideas. Hard rules:
- solves one concrete everyday problem people search for (work, money, files, text, images, dev, study, health basics, travel, small business)
- works 100% in the browser as ONE page (no server, no accounts, no API calls, no uploads to a server)
- global audience: nothing specific to a religion, a country or a language
- genuinely useful, not a toy; clear input -> clear result
Return ONLY JSON: {{"ideas":[{{"slug":"english-kebab-case-2-to-5-words","idea":"Arabic description of the tool's function: inputs, what it computes/produces, key features (40-300 chars)"}}]}}"""


def _get(url, params=None):
    try:
        r = requests.get(url, params=params, timeout=20, headers={"User-Agent": "md1-idea-scout"})
        return r.json() if r.status_code == 200 else {}
    except (requests.RequestException, ValueError):
        return {}


def gather_signals(limit=40):
    titles = []
    since = int(time.time()) - 30 * 86400
    for q in HN_QUERIES:
        data = _get("https://hn.algolia.com/api/v1/search", {"query": q, "tags": "ask_hn", "hitsPerPage": 15, "numericFilters": f"created_at_i>{since}"})
        titles += [h.get("title", "") for h in data.get("hits", [])]
    for site in SE_SITES:
        data = _get("https://api.stackexchange.com/2.3/questions", {"order": "desc", "sort": "hot", "site": site, "pagesize": 20, "filter": "default"})
        titles += [i.get("title", "") for i in data.get("items", [])]
    seen, out = set(), []
    for t in titles:
        t = re.sub(r"\s+", " ", re.sub(r"&[a-z#0-9]+;", " ", t)).strip()
        if len(t) > 15 and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t[:140])
    return out[:limit]


def valid_idea(item, taken):
    if not isinstance(item, dict):
        return None
    slug, idea = str(item.get("slug", "")).strip().lower(), str(item.get("idea", "")).strip()
    if not SLUG.match(slug) or slug in taken or not 40 <= len(idea) <= 400 or BLOCKED.search(idea) or BLOCKED.search(slug):
        return None
    return slug, idea


def load_queue():
    try:
        data = json.loads(QUEUE.read_text(encoding="utf-8"))
        return [(i["slug"], i["idea"]) for i in data.get("ideas", []) if i.get("slug") and i.get("idea")]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def save_queue(items):
    QUEUE.parent.mkdir(parents=True, exist_ok=True)
    QUEUE.write_text(json.dumps({"ideas": [{"slug": s, "idea": t} for s, t in items]}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def refill(complete, llm, taken, n=12, deadline=None):
    """Ask the model for fresh ideas from today's real signals; returns the number added."""
    signals = gather_signals()
    if len(signals) < 5:
        print("idea_source: not enough demand signals, queue not refilled")
        return 0
    prompt = PROMPT.format(signals="\n".join("- " + s for s in signals), existing=", ".join(sorted(taken))[:2500] or "none", n=n)
    try:
        raw = complete(prompt, llm, deadline=deadline)
        start, end = raw.find("{"), raw.rfind("}")
        ideas = json.loads(raw[start:end + 1]).get("ideas", [])
    except Exception as exc:  # noqa: BLE001 - a bad answer must never stop the run
        print(f"idea_source: model answer unusable ({type(exc).__name__})")
        return 0
    queue = load_queue()
    known = set(taken) | {s for s, _ in queue}
    added = 0
    for item in ideas:
        ok = valid_idea(item, known)
        if ok:
            queue.append(ok)
            known.add(ok[0])
            added += 1
    if added:
        save_queue(queue)
    print(f"idea_source: {added} new ideas queued")
    return added
