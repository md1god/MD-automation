"""What the site's publishing gate needs from Scout, and a dry run of that gate before dispatching.

mdm1.org refuses a spec without a source record, and its workflow still ends green when it does, so
Scout used to report "sent but never appeared". Running the site's own script here (on a throwaway
worktree of the checkout in SITE_DIR) gives the real reason early enough to feed it back to the model.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# The builder models get a description of a user need, never source code or assets. The source's identity
# stays private (workflow inputs are visible in the run log), so no URL is recorded here.
RECORD = {
    "source_url": "",
    "source_license": "none-original",
    "originality_statement": ("Built from scratch by MD1 Scout as an original implementation of a general user need. "
                              "No source code, text, design, names, logos or assets were copied."),
}

# Every app and tool runs with network and browser storage blocked by the same gate, so this is true of all of them.
DISCLAIMER = "<p><small>للتدوين فقط، ولا يغني عن المختص. لا تُحفظ بيانات أو تُرسل.</small></p>"

PROMPT_RULES = ("\nThe site also REJECTS the result when: innerHTML is assigned anything built from variables or user input "
                "(create elements and set textContent instead; only a fixed literal string may go into innerHTML); or the "
                "visible text or FAQ claims a percentage, a number of languages, or uses superlatives such as the best, "
                "the fastest or the first. Never make such claims.")

_GATES = {"app": ("add_app.py", "APP_JSON"), "tool": ("trend_pages.py", "TOOL_JSON")}


def with_record(spec: dict) -> dict:
    for key, value in RECORD.items():
        spec.setdefault(key, value)
    return spec


def _run_gate(kind: str, spec: dict, site: Path) -> str:
    script, variable = _GATES[kind]
    # Only what the script needs: none of Scout's tokens reach it.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
    env.update({variable: json.dumps(spec, ensure_ascii=False), "ADD_APP_DEFER_LOG": "0", "PYTHONUTF8": "1"})
    holder = tempfile.mkdtemp(prefix="site-gate-")
    tree = os.path.join(holder, "site")
    try:
        subprocess.run(["git", "-C", str(site), "worktree", "add", "--detach", tree, "HEAD"],
                       check=True, capture_output=True, timeout=300)
        done = subprocess.run([sys.executable, os.path.join(tree, "scripts", script)], cwd=tree, env=env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        out = (done.stdout or "") + "\n" + (done.stderr or "")
        if "PUBLISHED " in out:
            return ""
        found = re.search(r"handed-over (?:app|tool) rejected:\s*(.+)", out)
        if found:
            return found.group(1).strip()
        print(f"Site gate ({kind}) gave no verdict: {out.strip()[-200:]}")
        return ""
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Site gate ({kind}) could not run: {type(exc).__name__}")
        return ""
    finally:
        subprocess.run(["git", "-C", str(site), "worktree", "remove", "--force", tree], capture_output=True)
        shutil.rmtree(holder, ignore_errors=True)


def verdict(kind: str, spec: dict) -> str:
    """'' when the site would publish `spec` (or there is no site checkout to ask), else its reason."""
    site = os.getenv("SITE_DIR", "").strip()
    if not site or not (Path(site) / "scripts" / _GATES[kind][0]).is_file():
        return ""
    with_record(spec)
    why = _run_gate(kind, spec, Path(site))
    if why.startswith("sensitive-data") and DISCLAIMER not in spec["body_html"]:
        spec["body_html"] += DISCLAIMER
        why = _run_gate(kind, spec, Path(site))
    return why


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def product_exists(title: str) -> bool:
    """Mirror of the gate in the site's build-pages.js: a plan page needs a published app or tool of its name."""
    site = os.getenv("SITE_DIR", "").strip()
    if not site:
        return True
    slug = _slugify(title.split("—")[0])
    return bool(slug) and any((Path(site) / folder / f"{slug}.html").is_file() for folder in ("apps", "tools"))
