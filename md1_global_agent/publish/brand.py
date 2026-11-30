"""Brand names v2: one or two short, expressive English words ("GaugeGrid", "Fax Cleaner"), never Arabic or
transliterated Arabic, never generic, never a duplicate of anything already published.

Pipeline for every new page: propose (LLM or the model's own suggestion) -> REVIEW (a second LLM pass that must
approve or replace each name) -> deterministic gate (shape, banned words, uniqueness) -> deterministic fallback
built from the plain-English slug if the models are unavailable or keep failing.
"""
import json
import re

from . import naming

SHAPE = re.compile(r"^[A-Z][A-Za-z0-9]{2,13}(?: [A-Z][A-Za-z0-9]{1,11})?$")
BAD_WORDS = naming.FLUFF | naming.GENERIC | {"app", "tool", "tools", "page", "project", "plan", "new", "free"}
BATCH = 20


def norm(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def problem(name, taken=()):
    """'' when `name` is acceptable; otherwise a short English reason."""
    name = (name or "").strip()
    if re.search(r"[؀-ۿ]", name):
        return "Arabic letters are not allowed"
    if re.fullmatch(r"[A-Z0-9]{2,6}", name):
        return "initials are not a name: use real words (GaugeGrid, not GG)"
    if not SHAPE.match(name) or len(name) > 18:
        return "must be 1-2 words, Latin letters, each starting with a capital, at most 18 characters"
    words = {w.lower() for w in re.findall(r"[A-Z][a-z0-9]*", name)} | {name.lower()}
    if words & naming.TRANSLIT or norm(name) in naming.TRANSLIT:
        return "transliterated Arabic words are not allowed"
    if all(w in BAD_WORDS for w in re.findall(r"[a-z0-9]+", name.lower().replace(" ", " "))):
        return "too generic"
    if norm(name) in {norm(t) for t in taken}:
        return "already used by another page"
    return ""


def fallback(slug, taken=()):
    """Deterministic brand from the plain-English slug: its first two meaningful words ('Gaugegrid Pattern')."""
    words = [w for w in naming.tokens(slug) if w not in naming.STOP and w not in naming.FLUFF]
    words = words or naming.tokens(slug) or ["page"]
    taken_n = {norm(t) for t in taken}
    for n in (2, 3, 1):
        cand = " ".join(w.capitalize() for w in words[:n])
        if n == 3:
            cand = " ".join(w.capitalize() for w in words[:3])
        if len(cand) <= 18 and norm(cand) not in taken_n and not problem(cand, taken):
            return cand
    base = " ".join(w.capitalize() for w in words[:2])[:15]
    i = 2
    while norm(f"{base}{i}") in taken_n:
        i += 1
    return f"{base}{i}"


def _json(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


PROPOSE = (
    "You name small free web apps and tools for a global audience. For each item below invent ONE brand name: "
    "one or two short English words (CamelCase allowed, e.g. GaugeGrid, FaxCleaner, Pic2Text) that tells what it does "
    "at a glance, easy to say, Latin letters only, at most 16 characters. Never use Arabic or a transliterated Arabic "
    "word, never a generic word alone (Tool, App, Studio, Calculator), never reuse a name from the TAKEN list. "
    "Answer with ONLY a JSON object {{\"<slug>\": \"<Name>\"}} covering every slug.\n\nTAKEN: {taken}\n\nITEMS:\n{items}")
REVIEW = (
    "You are a strict naming reviewer. For each proposed name decide if it is a good product name: English, 1-2 words, "
    "expressive of what the item does, pronounceable, not generic, not transliterated Arabic, not confusable with an "
    "existing name. Answer with ONLY a JSON object {{\"<slug>\": \"ok\" or \"<better Name>\"}} covering every slug.\n\n"
    "TAKEN: {taken}\n\nITEMS (slug, what it does, proposed name):\n{items}")


def _lines(entries, proposals=None):
    out = []
    for e in entries:
        extra = f" | proposed: {proposals.get(e['slug'], '')}" if proposals is not None else ""
        out.append(f"- {e['slug']} | {(e.get('text') or '')[:140]}{extra}")
    return "\n".join(out)


def names_for(entries, taken, complete=None, llm=None, deadline=None, proposals=None):
    """entries: [{'slug','text'}]. Returns {slug: name}, every name already gated and unique (also among each other).
    `complete(prompt, llm, deadline)` is the LLM call; without it only the deterministic fallback is used."""
    taken = set(taken)
    result = {}
    for i in range(0, len(entries), BATCH):
        chunk = entries[i:i + BATCH]
        props = dict(proposals or {})
        if complete:
            try:
                props.update({k: str(v).strip() for k, v in _json(complete(
                    PROPOSE.format(taken=", ".join(sorted(taken))[:1500], items=_lines(chunk)), llm, deadline)).items()})
            except Exception:
                pass
            try:
                review = _json(complete(REVIEW.format(taken=", ".join(sorted(taken))[:1500], items=_lines(chunk, props)), llm, deadline))
                for slug, verdict in review.items():
                    verdict = str(verdict).strip()
                    if verdict.lower() != "ok":
                        props[slug] = verdict
            except Exception:
                pass
        for e in chunk:
            cand = props.get(e["slug"], "")
            if not cand or problem(cand, taken):
                cand = fallback(e["slug"], taken)
            result[e["slug"]] = cand
            taken.add(cand)
    return result


def name_one(slug, text, taken, complete=None, llm=None, deadline=None, proposal=None):
    props = {slug: proposal} if proposal else None
    return names_for([{"slug": slug, "text": text}], taken, complete, llm, deadline, props)[slug]


_chosen = {}


def chosen(slug, text, complete=None, llm=None, deadline=None):
    """name_one() against everything already published, remembered per slug so build retries keep the same name."""
    if slug not in _chosen:
        _chosen[slug] = name_one(slug, text, naming.existing_names() | set(_chosen.values()), complete, llm, deadline)
    return _chosen[slug]
