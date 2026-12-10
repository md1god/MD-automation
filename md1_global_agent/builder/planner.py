"""Turn a scored opportunity into a short, license-aware business/build plan.

Providers are tried in config order (free first). Credentials come from env vars (one
secret per provider) or, optionally, from an API_KEYS bundle (JSON or KEY=value lines).
Secret values are never printed.

Why these providers behave as they do (learned from real runs):
  opencode_cli  OpenCode's free models are refused over the API ("free tier can only be used
                from within OpenCode"), so we run the real `opencode` CLI instead.
  groq         model names are deprecated often; the models the key can use are listed first.
  github        GitHub Models; non-JSON answers are reported readably.
Each provider tries several models, so one dead model never stops the run.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import requests

PROVIDERS = {
    "opencode_cli": {"style": "cli", "key_env": ""},
    "opencode": {
        "url": "https://opencode.ai/zen/v1/chat/completions",
        "key_env": "OPENCODE_API_KEY",
        "style": "openai",
    },
    "groq": {
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "models_url": "https://api.groq.com/openai/v1/models",
        "key_env": "GROQ_API_KEY",
        "style": "openai",
    },
    "github": {
        "url": "https://models.github.ai/inference/chat/completions",
        "key_env": "GITHUB_TOKEN",
        "style": "openai",
        "extra_headers": {"Accept": "application/vnd.github+json",
                          "X-GitHub-Api-Version": "2022-11-28"},
    },
    "anthropic": {
        "url": "https://api.anthropic.com/v1/messages",
        "key_env": "ANTHROPIC_API_KEY",
        "style": "anthropic",
    },
}

DEFAULT_MODELS = {
    "opencode_cli": ["big-pickle", "mimo-v2.6-flash-free", "nemotron-3-ultra-free"],
    "opencode": ["big-pickle"],
    "groq": [],
    "github": ["openai/gpt-4o"],
    "anthropic": ["claude-sonnet-4-5"],
}

MAX_DISCOVERED = 4
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

LLM_DOWN = "llm-unavailable: "   # prefix callers use to tell "providers are down" from "bad answer"
MAX_FAILS = 2                    # consecutive failures before a model is benched
COOLDOWN = 900                   # seconds a benched model is skipped before it gets another chance
DEFAULT_MAX_TOKENS = 4000        # override with llm.max_tokens in config.yaml (a whole app needs far more)


class LLMUnavailable(RuntimeError):
    """No provider produced an answer (dead, slow, unconfigured or out of time) - not the prompt's fault."""


_HEALTH = {}   # (provider, model) -> (consecutive failures, time of the last one)


def reset_health() -> None:
    _HEALTH.clear()


def _is_benched(name: str, model: str) -> bool:
    fails, at = _HEALTH.get((name, model), (0, 0.0))
    return fails >= MAX_FAILS and time.time() - at < COOLDOWN


def _record(name: str, model: str, ok: bool) -> None:
    """A model that keeps timing out must not eat the whole budget again on every later call."""
    if ok:
        _HEALTH.pop((name, model), None)
    else:
        _HEALTH[(name, model)] = (_HEALTH.get((name, model), (0, 0.0))[0] + 1, time.time())


def _budget(deadline, default: int) -> int:
    """Per-call timeout: never longer than the time left before `deadline` (but at least 15 s)."""
    if not deadline:
        return default
    return int(max(15, min(default, deadline - time.time())))

PROMPTS = {
    "modify": (
        "This is an open-source project with a commercial-friendly license. Plan how to "
        "modify it into a differentiated product. Keep the license and copyright notice. "
        "Prefer a free-to-start model (free tier first, monetize later)."
    ),
    "rebuild_original": (
        "This is a closed trending product. Only its IDEA may be reused. Plan an ORIGINAL "
        "product that solves the same problem better: new name, new brand, new design, all "
        "code written from scratch. Copy nothing from it. Prefer a free-to-start model."
    ),
}


def _bundle_keys():
    """Optional API_KEYS bundle; tolerate JSON and KEY=value formats."""
    raw = os.getenv("API_KEYS", "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return {str(k).upper(): str(v) for k, v in data.items() if v}
    except (json.JSONDecodeError, TypeError):
        pass
    out = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        sep = "=" if "=" in line else (":" if ":" in line else None)
        if not sep:
            continue
        key, value = line.split(sep, 1)
        if value.strip():
            out[key.strip().upper()] = value.strip().strip('"').strip("'")
    if out:
        return out
    for token in raw.replace(",", " ").split():
        token = token.strip().strip('"').strip("'")
        if token.startswith("gsk_"):
            out["GROQ_API_KEY"] = token
    return out


def _key_for(provider: str, spec: dict):
    if not spec.get("key_env"):
        return None
    exact = [spec["key_env"], provider.upper(), f"{provider.upper()}_API_KEY"]
    bundle = _bundle_keys()
    for name in exact:
        value = os.getenv(name) or bundle.get(name.upper())
        if value:
            return value.strip()
    if provider != "github":
        for label, value in bundle.items():
            if provider.upper() in label:
                return value.strip()
    return None


def build_prompt(opp: dict) -> str:
    r, a = opp["repo"], opp["analysis"]
    return (
        f"{PROMPTS[opp['mode']]}\n\n"
        f"Opportunity: {r['full_name']}\nURL: {r['url']}\nCategory: {r['category']}\n"
        f"Description: {r['description']}\nPopularity: {r['stars']} | Score: {a['score']}\n\n"
        "اكتب الخطة كاملة باللغة العربية الفصحى المبسطة (يمكن إبقاء أسماء التقنيات بالإنجليزية). "
        "لا تذكر اسم المشروع المصدر أو رابطه أو اسم مطوّره في أي موضع من إجابتك، وصِف الفكرة والمشكلة فقط.\n"
        "استخدم Markdown بهذه الأقسام بالترتيب: 1) الجمهور المستهدف 2) نقاط التميز (لماذا نختار منتجنا) "
        "3) نطاق النسخة الأولى (8 مهام كحد أقصى) 4) التسعير ونموذج الربح "
        "5) خطة الانتشار العالمية بقنوات مجانية 6) المخاطر (قانونية وتقنية) 7) الاسم المقترح والجملة التسويقية.\n"
        "في القسم السابع اكتب سطرين بالضبط بهذا الشكل:\n"
        "الاسم المقترح: <اسم إنجليزي قصير من كلمة أو كلمتين يشرح وظيفة المشروع، بحروف لاتينية فقط؛ لا حروف عربية ولا كلمة عربية مكتوبة بحروف لاتينية؛ غير مكرر>\n"
        "الجملة التسويقية: <جملة واحدة>\n"
        "كن محددًا وعمليًا. طول الخطة بين 3500 و5500 حرف: اكتب من 4 إلى 6 نقاط مفصلة تحت كل قسم "
        "(لا تكتفِ بسطر واحد)، مع أرقام وأمثلة ملموسة."
    )


# ---------------------------------------------------------------- model discovery

def _size_hint(model_id: str) -> int:
    nums = [int(n) for n in re.findall(r"(\d+)b", model_id.lower())]
    return max(nums) if nums else 0


def discover_groq(key: str, spec: dict):
    """Chat models this key can use, largest first."""
    resp = requests.get(spec["models_url"], headers={"Authorization": f"Bearer {key}"}, timeout=30)
    resp.raise_for_status()
    skip = ("whisper", "tts", "guard", "playai", "orpheus", "embed", "distil")
    ids = [m["id"] for m in resp.json().get("data", [])
           if m.get("active", True) and not any(w in m["id"].lower() for w in skip)]
    ids.sort(key=lambda i: (_size_hint(i), "gpt-oss" in i), reverse=True)
    return ids


def discover_opencode_cli():
    """Free models the installed CLI knows about (`opencode models opencode`)."""
    out = subprocess.run(["opencode", "models", "opencode"], capture_output=True, text=True,
                         timeout=60, cwd=tempfile.gettempdir())
    names = [ANSI.sub("", ln).strip().split("/")[-1] for ln in out.stdout.splitlines()]
    return [n for n in names if n == "big-pickle" or n.endswith("-free")]


DISCOVER = {"groq": discover_groq}


def _models_for(name: str, llm: dict, key):
    configured = llm.get("models", {}).get(name, DEFAULT_MODELS[name])
    configured = [configured] if isinstance(configured, str) else list(configured)
    found = []
    try:
        if name in DISCOVER:
            found = DISCOVER[name](key, PROVIDERS[name])
        elif name == "opencode_cli" and shutil.which("opencode"):
            found = discover_opencode_cli()
    except Exception:
        found = []
    if found and name in ("groq", "opencode_cli"):
        configured = [m for m in configured if m in found]   # drop deprecated names
    order = []
    for m in configured + found[:MAX_DISCOVERED]:
        if m not in order:
            order.append(m)
    return order


# ---------------------------------------------------------------- calls

def _run_group(cmd: list, timeout: float, cwd: str) -> subprocess.CompletedProcess:
    """Like subprocess.run, but a timeout kills the WHOLE process group.

    subprocess.run only kills the direct child; helpers spawned by the CLI keep the output pipes open,
    so it blocks forever and the whole job is cancelled at its time limit.
    """
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            cwd=cwd, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout)
    except BaseException:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        try:
            proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:      # a helper escaped the group and still holds a pipe: abandon it
            pass
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _call_cli(model: str, prompt: str, timeout: int = 240) -> str:
    if not shutil.which("opencode"):
        raise RuntimeError("opencode CLI not installed (npm i -g opencode-ai)")
    with tempfile.TemporaryDirectory() as empty:        # no repo files for the agent to touch
        try:
            done = _run_group(["opencode", "run", "--model", f"opencode/{model}", prompt], timeout, empty)
        except subprocess.TimeoutExpired:
            # never str() the exception: it contains the whole command line, i.e. the prompt
            raise RuntimeError(f"cli timeout after {timeout}s") from None
    text = ANSI.sub("", done.stdout or "")
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("> ")]
    text = "\n".join(lines).strip()
    if done.returncode != 0 or not text:
        err = ANSI.sub("", (done.stderr or done.stdout or "")).strip()[:300]
        raise RuntimeError(f"cli exit {done.returncode}: {err or 'empty answer'}")
    return text


def _call_http(name: str, model: str, prompt: str, key: str, timeout: int = 180,
               max_tokens: int = DEFAULT_MAX_TOKENS) -> str:
    spec = PROVIDERS[name]
    if spec["style"] == "anthropic":
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01",
                   "content-type": "application/json"}
    else:
        headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
    headers.update(spec.get("extra_headers", {}))
    body = {"model": model, "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt}]}
    resp = requests.post(spec["url"], headers=headers, json=body, timeout=timeout)
    if not resp.ok:
        raise RuntimeError(f"{resp.status_code}: {resp.text[:300]}")
    try:
        data = resp.json()
    except ValueError:
        raise RuntimeError(f"non-JSON answer (HTTP {resp.status_code}): {resp.text[:120]!r}")
    if spec["style"] == "anthropic":
        text = "".join(b.get("text", "") for b in data.get("content", []))
        cut = data.get("stop_reason") == "max_tokens"
    else:
        choice = (data.get("choices") or [{}])[0]
        text = (choice.get("message") or {}).get("content") or ""
        cut = choice.get("finish_reason") == "length"
    if not text.strip():
        raise RuntimeError("empty answer")
    if cut:
        # A cut-off app ends in the middle of a statement ("js syntax error: Unexpected end of input").
        # Fail this model so the next one gets a turn, instead of returning half an answer.
        raise RuntimeError(f"answer cut off at the {max_tokens}-token limit")
    return text


def complete(prompt: str, llm: dict = None, deadline: float = None) -> str:
    """Run `prompt` through the configured providers (free first). Answering provider -> complete.used.

    `deadline` (epoch seconds) stops further attempts once passed, so a slow chain cannot hang a job.
    """
    llm = llm or {}
    try:
        limit = max(1000, int(llm.get("max_tokens", DEFAULT_MAX_TOKENS)))
    except (TypeError, ValueError):
        limit = DEFAULT_MAX_TOKENS
    errors = []
    complete.used = None
    queue = [(n, None) for n in llm.get("providers", ["opencode_cli", "groq", "github"])]
    for name, only in queue:                       # the list may grow: deferred CLI models are appended
        spec = PROVIDERS.get(name)
        if not spec:
            errors.append(f"{name}: unsupported provider")
            continue
        key = _key_for(name, spec)
        if spec["style"] != "cli" and not key:
            errors.append(f"{name}: no key")
            continue
        models = only or _models_for(name, llm, key)
        if not models:
            errors.append(f"{name}: no usable model")
            continue
        for i, model in enumerate(models):
            if deadline and time.time() > deadline:
                errors.append("deadline reached")
                raise LLMUnavailable("no LLM provider succeeded -> " + " | ".join(errors))
            if _is_benched(name, model):
                errors.append(f"{name}/{model}: skipped (failing)")
                continue
            try:
                if spec["style"] == "cli":
                    text = _call_cli(model, prompt, _budget(deadline, 240))
                else:
                    text = _call_http(name, model, prompt, key, _budget(deadline, 180), max_tokens=limit)
                _record(name, model, True)
                complete.used = f"{name}/{model}"
                return text
            except Exception as exc:
                _record(name, model, False)
                errors.append(f"{name}/{model}: {str(exc)[:200]}")
                rest = models[i + 1:]
                if only is None and rest and str(exc).startswith("cli timeout"):
                    queue.append((name, rest))     # try the other providers first, come back if there is time
                    break
    raise LLMUnavailable("no LLM provider succeeded -> " + " | ".join(errors))


complete.used = None


def make_plan(opp: dict, llm: dict = None) -> str:
    """Return the plan text. The provider/model that answered is stored in make_plan.used."""
    make_plan.used = None
    text = complete(build_prompt(opp), llm)
    make_plan.used = complete.used
    return text


make_plan.used = None


def expand_plan(plan_md: str, problem: str, llm: dict = None, deadline: float = None) -> str:
    """Ask the model to rewrite a plan the page gate rejected (too short / no name). Same sections, more detail."""
    prompt = (
        f"الخطة التالية رُفضت قبل النشر للسبب التالي: {problem}.\n"
        "أعد كتابتها كاملة بنفس الأقسام السبعة وبنفس الترتيب، ووسّع كل قسم بتفاصيل عملية وأرقام وأمثلة ملموسة "
        "(4 إلى 6 نقاط تحت كل قسم). الطول المطلوب بين 3500 و5500 حرف. باللغة العربية الفصحى المبسطة. "
        "في القسم السابع اكتب سطرين بالضبط بهذا الشكل:\n"
        "الاسم المقترح: <اسم إنجليزي قصير من كلمة أو كلمتين يشرح وظيفة المشروع، بحروف لاتينية فقط؛ لا حروف عربية ولا كلمة عربية مكتوبة بحروف لاتينية؛ غير مكرر>\n"
        "الجملة التسويقية: <جملة واحدة>\n"
        "لا تذكر أي اسم مشروع مصدر أو رابط.\n\n"
        f"الخطة الحالية:\n{plan_md[:6000]}"
    )
    return complete(prompt, llm, deadline)
