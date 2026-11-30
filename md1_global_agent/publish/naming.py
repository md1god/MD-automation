"""Naming rules for new apps/tools: short, plain, globally understandable, never a duplicate.

- slug: 2-4 plain English words that say what it does ("pdf-page-organizer"), no coined brand words
  (studio, lab, lens, forge ...), no language/place fillers (arabic, local, offline, browser) and no
  transliterated Arabic brand names.
- h1 (the visible product name): the INITIALS of the plain-English slug words, upper-case ("pdf-page-organizer" ->
  "PPO"), made unique across the whole site. The long descriptive text stays in the page title/description/body.
- duplicates: a new slug that shares 2+ meaningful words with a page that already exists is rejected,
  so the site stops growing 7 versions of the same photo editor.
"""
import json
import re
from pathlib import Path

import requests

FLUFF = {"studio", "lab", "lens", "forge", "workbench", "atlas", "lantern", "desk", "vault", "hub", "pro", "canvas", "weave",
         "compass", "pulse", "nexus", "spark", "suite", "ultimate", "master", "smart", "magic", "cosmic", "arabic", "local",
         "offline", "browser", "online", "free", "best", "super", "mega", "ai"}
# transliterated Arabic words that were used as brand names (khafeef, mizan ...): extend as new ones appear
TRANSLIT = {"khafeef", "mizan", "namaa", "darbi", "midad", "nazam", "nutq", "miqass", "aqar", "majlis", "sanad", "hisab", "dalil",
            "madar", "qirtas", "ufuq", "kanz", "wasl", "raqim", "bayan", "mizanak", "tarteeb", "sijill", "safha", "nahw"}
STOP = {"to", "for", "and", "of", "the", "in", "with", "a", "an", "tool", "tools", "app", "apps", "maker", "page", "from", "into", "by"}
GENERIC = {"calculator", "converter", "planner", "tracker", "editor", "generator", "checker", "counter", "viewer", "formatter",
           "cleaner", "builder", "finder", "picker", "comparer", "estimator", "timer", "inspector", "validator"}
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+){1,3}$")
SITE = "https://mdm1.org"
_cache = {}


def tokens(slug):
    return [t for t in slug.lower().split("-") if t]


def core(slug):
    return {t for t in tokens(slug) if t not in STOP and t not in GENERIC and t not in FLUFF}


def existing_slugs():
    """Every published app/tool slug: local site checkout if present, else the live data files."""
    _load_site()
    return _cache["slugs"]


def existing_names():
    """Every visible product name (h1) already used by an app/tool."""
    _load_site()
    return _cache["names"]


def _load_site():
    if "slugs" in _cache:
        return
    out, names = set(), set()
    for name, key in (("apps.json", "apps"), ("tools.json", "tools")):
        data = None
        for p in (Path("site/data") / name, Path(__file__).resolve().parents[2] / "site" / "data" / name):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                break
            except (OSError, ValueError):
                continue
        if data is None:
            try:
                r = requests.get(f"{SITE}/data/{name}", timeout=20)
                data = r.json() if r.status_code == 200 else None
            except (requests.RequestException, ValueError):
                data = None
        rows = (data or {}).get(key, data if isinstance(data, list) else []) if isinstance(data, (dict, list)) else []
        out |= {r.get("slug") for r in rows if isinstance(r, dict) and r.get("slug")}
        names |= {r.get("h1") for r in rows if isinstance(r, dict) and r.get("h1")}
    # names already used by project-plan pages and by the retrofit map count as taken too
    for fname in ("pages-registry.json", "data/names.json"):
        data = None
        for p in (Path("site") / fname, Path(__file__).resolve().parents[2] / "site" / fname):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                break
            except (OSError, ValueError):
                continue
        if data is None:
            try:
                r = requests.get(f"{SITE}/{fname}", timeout=20)
                data = r.json() if r.status_code == 200 else None
            except (requests.RequestException, ValueError):
                data = None
        if fname == "data/names.json" and isinstance(data, dict):
            names |= {str(v) for v in data.values() if v}
        elif isinstance(data, (list, dict)):
            rows = data if isinstance(data, list) else list(data.values())
            for r in rows:
                t = r.get("title", "") if isinstance(r, dict) else ""
                if "— خطة مشروع كاملة" in t:
                    names.add(t.split(" — ")[0].strip())
    _cache["slugs"], _cache["names"] = out, names


def similar(slug, others):
    """The first existing slug that does the same job (shares 2+ meaningful words, or all of the new one's), else ''."""
    mine = core(slug)
    for o in others:
        if o == slug:
            return o
        theirs = core(o)
        shared = mine & theirs
        if len(shared) >= 2 or (mine and (mine <= theirs or theirs <= mine) and shared):
            return o
    return ""


def slug_problem(slug, others=None):
    """'' if the slug is a clean, non-duplicate name, else the reason."""
    if not SLUG.match(slug or ""):
        return "slug must be 2-4 plain English words joined by hyphens"
    bad = [t for t in tokens(slug) if t in FLUFF or t in TRANSLIT]
    if bad:
        return "slug uses a coined/filler word (%s): name the tool by what it does, e.g. pdf-page-organizer" % ", ".join(bad)
    dup = similar(slug, existing_slugs() if others is None else others)
    if dup:
        return "too similar to the existing '%s': choose a different tool, do not make another version of it" % dup
    return ""


def h1_problem(h1):
    h1 = (h1 or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 &'+./-]*", h1):
        return "h1 must be a short English product name in Latin letters (e.g. 'PDF Page Organizer'), not an Arabic sentence"
    if len(h1.split()) > 4 or len(h1) > 32:
        return "h1 must be at most 4 words / 32 characters"
    return ""


def problem(spec, others=None):
    """Whole-spec naming check used by the page builders ('' = fine)."""
    return h1_problem(spec.get("h1")) or slug_problem(spec.get("slug"), others)


def short_name(slug):
    """Initials of the slug's words (stop words like 'to/for/of' skipped): 'image-format-converter' -> 'IFC'."""
    words = [t for t in tokens(slug) if t not in {"to", "for", "of", "the", "in", "and", "with", "a", "an"}]
    if len(words) < 2:
        return (words[0][:3] if words else "APP").upper()
    return "".join(w[0] for w in words)[:5].upper()


def unique_short_name(slug, taken):
    """short_name(), made unique against `taken` by extending with letters of the last word, then a number."""
    taken = {str(t).upper() for t in taken}
    base = short_name(slug)
    if base not in taken:
        return base
    last = [t for t in tokens(slug) if t not in STOP][-1:] or [""]
    for extra in range(2, 5):
        cand = (base[:-1] + last[0][:extra]).upper()
        if len(cand) <= 6 and cand not in taken:
            return cand
    i = 2
    while f"{base}{i}" in taken:
        i += 1
    return f"{base}{i}"


_STOP = {"to", "for", "of", "the", "in", "and", "with", "a", "an"}


def expansion(slug):
    """'outreach-message-generator' -> 'Outreach Message Generator' (what the short name stands for)."""
    return " ".join(w.capitalize() for w in str(slug).split("-") if w not in _STOP)
