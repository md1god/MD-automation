"""Demand-driven idea queue for new free tools (replaces the old hard-coded, region-specific list).

Signals (free, no key): real questions people post today - Hacker News "Ask HN: is there a tool..." plus hot
questions from many everyday Stack Exchange communities (money, travel, cooking, parenting, fitness, DIY, work...).
The site is for EVERYONE: no audience, gender, age, religion, country or job is excluded, and the queue is served
round-robin by category so no single kind of tool dominates. The model turns them into buildable, GLOBAL, single-page
tool ideas. Nothing is invented as a statistic: signals are only inspiration, and each idea is validated and
de-duplicated before it enters memory/tool_ideas.json, which pick_idea() drains.
"""
import json
import re
import time
from pathlib import Path

from publish import naming

import requests

QUEUE = Path(__file__).resolve().parent.parent / "memory" / "tool_ideas.json"
HN_QUERIES = ["is there a tool", "is there a website that", "i wish there was an app", "looking for a simple tool"]
SE_SITES = ["webapps", "superuser", "money", "travel", "cooking", "parenting", "fitness", "diy", "lifehacks", "workplace", "academia", "photo", "pets", "gardening"]
CATEGORIES = ["money", "work-career", "study-learning", "health-fitness", "family-kids", "home-diy", "cooking-food", "travel", "text-writing", "images-media", "files-data", "dev-it", "small-business", "fun-games", "life-planning"]
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+){1,5}$")

PROMPT = """You are a product researcher for a free multi-language web-tools site used by EVERYONE in the world: adults and children, men and women, students, employed and unemployed people, parents, retirees, freelancers, small-business owners, of every religion and country. Never exclude or target a group.
Real questions people asked recently (inspiration only, do not copy names):
{signals}

Already built or queued (do NOT repeat or rephrase these): {existing}

Propose {n} NEW tool ideas covering DIFFERENT categories from this list, at most 2 per category and aiming for as many categories as possible: {categories}.
Hard rules:
- solves one concrete everyday problem people search for; a normal non-technical person should be able to use it
- works 100% in the browser as ONE page (no server, no accounts, no API calls, no uploads to a server)
- genuinely useful, not a toy; clear input -> clear result
- NAMES: the slug is 2-4 plain English words saying exactly what the tool does (e.g. rent-split-calculator, pdf-page-organizer). Never use invented brand words (studio, lab, lens, forge, desk, hub, atlas, canvas, pro), never 'arabic/local/offline/browser', never transliterated Arabic. Never a second version of something already built.
Return ONLY JSON: {{"ideas":[{{"slug":"english-kebab-case-2-to-4-plain-words-that-say-what-it-does","category":"one of the categories","idea":"Arabic description of the tool's function: inputs, what it computes/produces, key features (40-300 chars)"}}]}}"""


def _get(url, params=None):
    try:
        r = requests.get(url, params=params, timeout=20, headers={"User-Agent": "md1-idea-scout"})
        return r.json() if r.status_code == 200 else {}
    except (requests.RequestException, ValueError):
        return {}


def gather_signals(limit=60):
    """Questions from many communities, interleaved so no single (e.g. tech) source dominates."""
    sources = []
    since = int(time.time()) - 30 * 86400
    hn = []
    for q in HN_QUERIES:
        data = _get("https://hn.algolia.com/api/v1/search", {"query": q, "tags": "ask_hn", "hitsPerPage": 8, "numericFilters": f"created_at_i>{since}"})
        hn += [h.get("title", "") for h in data.get("hits", [])]
    sources.append(hn)
    for site in SE_SITES:
        data = _get("https://api.stackexchange.com/2.3/questions", {"order": "desc", "sort": "hot", "site": site, "pagesize": 6, "filter": "default"})
        sources.append([i.get("title", "") for i in data.get("items", [])])
    seen, out = set(), []
    for rank in range(12):
        for src in sources:
            if rank < len(src):
                t = re.sub(r"\s+", " ", re.sub(r"&[a-z#0-9]+;", " ", src[rank])).strip()
                if len(t) > 15 and t.lower() not in seen:
                    seen.add(t.lower())
                    out.append(t[:140])
    return out[:limit]


def valid_idea(item, taken):
    if not isinstance(item, dict):
        return None
    slug, idea = str(item.get("slug", "")).strip().lower(), str(item.get("idea", "")).strip()
    cat = str(item.get("category", "")).strip().lower()
    if cat not in CATEGORIES:
        cat = "other"
    if not SLUG.match(slug) or slug in taken or not 40 <= len(idea) <= 400 or naming.slug_problem(slug, list(taken) + sorted(naming.existing_slugs())):
        return None
    return slug, idea, cat


def _read():
    try:
        return json.loads(QUEUE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def load_queue():
    """[(slug, idea)] in stored order."""
    return [(i["slug"], i["idea"]) for i in _read().get("ideas", []) if i.get("slug") and i.get("idea")]


def load_full():
    return [(i["slug"], i["idea"], i.get("category", "other")) for i in _read().get("ideas", []) if i.get("slug") and i.get("idea")]


def recent_categories():
    return list(_read().get("recent", []))


def mark_used(category):
    data = _read()
    data["recent"] = (list(data.get("recent", [])) + [category])[-8:]
    QUEUE.parent.mkdir(parents=True, exist_ok=True)
    QUEUE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def pick_diverse(is_known):
    """Next unpublished idea from the category used longest ago (never-used categories first)."""
    left = [i for i in load_full() if not is_known(i[0])]
    if not left:
        return None
    recent = recent_categories()
    def age_rank(item):          # larger = used longer ago / never
        cat = item[2]
        return 99 if cat not in recent else len(recent) - 1 - max(i for i, c in enumerate(recent) if c == cat)
    best = max(left, key=age_rank)       # max() keeps the earliest of equals
    mark_used(best[2])
    return best[0], best[1]


def save_queue(items):
    data = _read()
    data["ideas"] = [{"slug": s, "idea": t, "category": c} for s, t, c in items]
    QUEUE.parent.mkdir(parents=True, exist_ok=True)
    QUEUE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def refill(complete, llm, taken, n=15, deadline=None):
    """Ask the model for fresh ideas from today's real signals; returns the number added."""
    signals = gather_signals()
    if len(signals) < 5:
        print("idea_source: not enough demand signals, queue not refilled")
        return 0
    prompt = PROMPT.format(signals="\n".join("- " + s for s in signals), existing=", ".join(sorted(taken))[:2500] or "none", n=n, categories=", ".join(CATEGORIES))
    try:
        raw = complete(prompt, llm, deadline=deadline)
        start, end = raw.find("{"), raw.rfind("}")
        ideas = json.loads(raw[start:end + 1]).get("ideas", [])
    except Exception as exc:  # noqa: BLE001 - a bad answer must never stop the run
        print(f"idea_source: model answer unusable ({type(exc).__name__})")
        return 0
    queue = load_full()
    known = set(taken) | {i[0] for i in queue}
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
