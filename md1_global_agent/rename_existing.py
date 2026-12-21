"""Rename existing pages (apps, tools, project plans) with expressive 1-2 word English brand names.

Reads the site checkout (SITE_DIR), asks the LLM for names, has a second LLM pass review them, gates them (shape,
banned words, uniqueness against EVERYTHING on the site) and records the result in <site>/data/names.json:
  {"apps/<slug>": "GaugeGrid", "tools/<slug>": "...", "pages/<n>": "..."}
The site's scripts/apply_names.py then applies the map. Time-boxed per run (RENAME_LIMIT items, RENAME_MINUTES);
repeat runs continue where the last stopped. Run from md1_global_agent/:  python rename_existing.py
"""
import json
import os
import re
import sys
import time
from pathlib import Path

import yaml

from builder import planner
from publish import brand, naming

SUFFIX = " — خطة مشروع كاملة"


def _load(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def plan_pitch(site, num):
    try:
        t = (site / "pages" / f"{num}.html").read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r'<meta name="description" content="([^"]*)"', t)
    return m.group(1)[:140] if m else ""


def needs_rename(name):
    return bool(brand.problem(name, ()))


def collect(site, names):
    """[(key, current_name, slug, text)] for every page whose visible name is not a proper brand yet."""
    out = []
    apps = _load(site / "data/apps.json", {"apps": []})["apps"]
    tools = _load(site / "data/tools.json", [])
    tools = tools["tools"] if isinstance(tools, dict) else tools
    for kind, rows in (("apps", apps), ("tools", tools)):
        for r in rows:
            key = f"{kind}/{r['slug']}"
            if key not in names and needs_rename(r.get("h1", "")):
                out.append((key, r.get("h1", ""), r["slug"], r.get("description") or r.get("title", "")))
    for e in _load(site / "pages-registry.json", []):
        # Older registry snapshots can contain rows without a numeric page id.
        # Ignore malformed rows instead of crashing the whole scheduled naming job.
        if not isinstance(e, dict):
            continue
        raw_number = e.get("number")
        if raw_number is None:
            continue
        number = str(raw_number).strip()
        if not re.fullmatch(r"\\d+", number):
            continue
        key = f"pages/{number}"
        title = e.get("title")
        t = title.strip() if isinstance(title, str) else ""
        cur = t[: -len(SUFFIX)].strip() if t.endswith(SUFFIX) else t
        if key not in names and needs_rename(cur):
            out.append((key, cur, f"plan-{number}", plan_pitch(site, number) or cur))
    return out


def main():
    site = Path(os.environ.get("SITE_DIR", "../site")).resolve()
    limit = int(os.environ.get("RENAME_LIMIT", "200"))
    deadline = time.time() + 60 * int(os.environ.get("RENAME_MINUTES", "100"))
    config = yaml.safe_load(open("config.yaml", encoding="utf-8"))
    llm = config.get("llm", {})
    names_f = site / "data" / "names.json"
    names = _load(names_f, {})
    todo = collect(site, names)
    print(f"{len(todo)} pages still need a brand name; doing up to {limit}")
    taken = set(naming.existing_names()) | set(names.values())
    done = 0
    for i in range(0, min(limit, len(todo)), brand.BATCH):
        if time.time() > deadline:
            break
        chunk = todo[i:i + brand.BATCH]
        entries = [{"slug": slug, "text": text} for _, _, slug, text in chunk]
        try:
            got = brand.names_for(entries, taken, planner.complete, llm, deadline)
        except Exception as exc:
            print("batch failed:", str(exc)[:120])
            continue
        for key, cur, slug, _ in chunk:
            new = got.get(slug, "")
            if not new or (slug.startswith("plan-") and re.fullmatch(r"Plan ?\d*", new)):
                continue                    # the models were down: leave it for the next run rather than a placeholder
            names[key] = new
            taken.add(new)
            done += 1
        names_f.parent.mkdir(exist_ok=True)
        names_f.write_text(json.dumps(names, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"named {done} so far")
    print(f"done: {done} new names, {len(todo) - done} remaining")
    return 0


if __name__ == "__main__":
    sys.exit(main())
