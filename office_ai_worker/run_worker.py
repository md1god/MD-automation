#!/usr/bin/env python3
"""Owner-scoped Office AI task worker.

Runs only in the owner's GitHub Actions repository. Provider keys never leave
this runner and are never sent to the Supabase relay. Every successful AI result
is returned as needs_review, not auto-approved or auto-published.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

RELAY_URL = os.environ.get("OFFICE_RELAY_URL", "").rstrip("/")
PUBLIC_KEY = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "")
QUEUE_SECRET = os.environ.get("OFFICE_AI_WORKER_SECRET", "")
OWNER_ID = os.environ.get("OFFICE_OWNER_USER_ID", "")
ZEN_KEY = os.environ.get("OPENCODE_API_KEY", "")
GROQ_KEY = os.environ.get("GROQ_API_KEY", "")
OPENROUTER_KEY = os.environ.get("OPENROUTER_API_KEY", "")

MAX_TASKS = 1
MAX_ATTEMPTS = 4
MAX_DESCRIPTION = 6000
MAX_OUTPUT = 12000
HTTP_TIMEOUT = 70


class WorkerError(Exception):
    pass


class TransientWorkerError(WorkerError):
    """Provider/network issue that may recover on the next scheduled run."""
    pass


def http_json(url: str, method: str = "GET", headers: dict[str, str] | None = None,
              payload: dict[str, Any] | None = None, timeout: int = HTTP_TIMEOUT) -> tuple[int, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body, method=method, headers={
        "Accept": "application/json",
        "User-Agent": "MDM1-Office-AI-Worker/1.0",
        **(headers or {}),
        **({"Content-Type": "application/json"} if body is not None else {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read(2_000_000)
            return response.status, json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read(4000).decode("utf-8", "replace")
        try:
            data = json.loads(raw)
        except Exception:
            data = {"error": raw[:1000]}
        return exc.code, data
    except Exception as exc:
        raise TransientWorkerError(type(exc).__name__ + ": " + str(exc)[:250]) from exc


def relay(action: str, extra: dict[str, Any]) -> dict[str, Any]:
    if not RELAY_URL or not PUBLIC_KEY or not QUEUE_SECRET:
        raise WorkerError("Office relay configuration is incomplete.")
    _, data = http_json(
        RELAY_URL, "POST",
        {
            "apikey": PUBLIC_KEY,
            "x-office-ai-worker-secret": QUEUE_SECRET,
        },
        {"action": action, **extra},
        timeout=30,
    )
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise WorkerError("Office relay rejected " + action + ": " +
                          str((data or {}).get("error", "invalid response"))[:200])
    return data


def model_ids(data: Any) -> list[str]:
    rows = data.get("data", []) if isinstance(data, dict) else []
    if not isinstance(rows, list):
        rows = data.get("models", []) if isinstance(data, dict) else []
    found: list[str] = []
    for item in rows:
        if isinstance(item, dict):
            model_id = item.get("id") or item.get("name")
            if isinstance(model_id, str) and model_id.strip():
                found.append(model_id.strip().removeprefix("opencode/"))
    # The legacy Zen /models catalog is OpenAI-style and does not expose each
    # model's protocol family. Prefer families currently documented for the
    # Chat Completions endpoint, then retain other live IDs as fallbacks.
    unique = list(dict.fromkeys(found))
    chat_hints = ("qwen", "glm", "minimax", "kimi", "deepseek", "big-pickle",
                  "nemotron", "hy3", "ling", "mimo", "grok")
    preferred = [model for model in unique if model.lower().startswith(chat_hints)]
    remaining = [model for model in unique if model not in preferred]
    return preferred + remaining


def model_catalog(base: str, key: str, extra_headers: dict[str, str] | None = None) -> list[str]:
    status, data = http_json(
        base.rstrip("/") + "/models",
        headers={"Authorization": "Bearer " + key, **(extra_headers or {})},
        timeout=25,
    )
    if status in (401, 403):
        raise WorkerError("Provider rejected its configured key (HTTP " + str(status) + ").")
    if status in (408, 409, 425, 429) or status >= 500:
        raise TransientWorkerError("Model catalog temporarily unavailable (HTTP " + str(status) + ").")
    if status >= 400:
        raise WorkerError("Model catalog unavailable (HTTP " + str(status) + ").")
    ids = model_ids(data)
    if not ids:
        raise WorkerError("Provider returned no selectable model IDs.")
    return ids[:12]


def response_text(data: Any) -> str:
    try:
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            return "\n".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict)
            ).strip()
    except Exception:
        pass
    return ""


def chat_with_provider(name: str, base: str, key: str, task: dict[str, Any],
                       extra_headers: dict[str, str] | None = None) -> tuple[str, str]:
    headers = {"Authorization": "Bearer " + key, **(extra_headers or {})}
    candidates = model_catalog(base, key, extra_headers)
    title = str(task.get("title") or "مهمة مكتبية")[:180]
    description = str(task.get("description") or "")[:MAX_DESCRIPTION]
    agent = str(task.get("agent_id") or "office-employee")[:80]
    system = (
        "أنت موظف متخصص داخل شركة MDM1. نفّذ الجزء التحليلي/الكتابي من المهمة فقط. "
        "لا تدّعِ أنك نشرت أو أرسلت أو اشتريت أو بعت أو غيّرت حسابًا أو نفّذت إجراءً خارجيًا. "
        "لا تطلب أو تكشف مفاتيح أو كلمات مرور. لا تخترع أرقامًا أو حقائق؛ اذكر ما ينقصك. "
        "اكتب بالعربية الواضحة، وقدّم نتيجة عملية قابلة للمراجعة من المدير. "
        "أي محتوى تسويقي أو رسالة عميل هي مسودة تحتاج موافقة، وليست منشورًا أو رسالة مرسلة."
    )
    user = (
        "اسم الموظف: " + agent + "\n"
        "عنوان المهمة: " + title + "\n\n"
        "وصف المهمة:\n" + (description or "أنجز تحليلاً أوليًا وحدد المعلومات الناقصة.")
        + "\n\nاخرج النتيجة مع ملخص تنفيذي وخطوات تالية ومصادر/افتراضات عند الحاجة."
    )
    last_error = "No compatible model returned a usable response."
    for model in candidates:
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
            "max_tokens": 2200,
        }
        status, data = http_json(
            base.rstrip("/") + "/chat/completions",
            "POST", headers, payload, timeout=HTTP_TIMEOUT
        )
        if status in (401, 403):
            # A provider catalog can be readable while a specific model is not
            # enabled for this API surface (e.g. Zen's OpenCode-only free models).
            # Try the next live catalog model before falling back to another provider.
            last_error = name + " model " + model + " is not accessible from this API (HTTP " + str(status) + ")"
            continue
        if status in (408, 409, 425, 429) or status >= 500:
            raise TransientWorkerError(name + " temporarily unavailable (HTTP " + str(status) + ").")
        if status >= 400:
            last_error = name + " model " + model + " returned HTTP " + str(status)
            continue
        text = response_text(data)
        if text:
            return model, text[:MAX_OUTPUT]
        last_error = name + " returned an empty or unsupported response for " + model
    raise WorkerError(last_error)


def run_model(task: dict[str, Any]) -> tuple[str, str, str]:
    errors: list[str] = []
    transient_errors: list[str] = []
    providers = [
        ("opencode-zen", "https://opencode.ai/zen/v1", ZEN_KEY, {}),
        ("groq", "https://api.groq.com/openai/v1", GROQ_KEY, {}),
        ("openrouter", "https://openrouter.ai/api/v1", OPENROUTER_KEY, {
            "HTTP-Referer": "https://mdm1.org/office/",
            "X-Title": "MDM1 Office",
        }),
    ]
    for name, base, key, headers in providers:
        if not key:
            continue
        try:
            model, text = chat_with_provider(name, base, key, task, headers)
            return name, model, text
        except TransientWorkerError as exc:
            transient_errors.append(name + ": " + str(exc))
            errors.append(name + ": " + str(exc))
        except WorkerError as exc:
            errors.append(name + ": " + str(exc))
    if not any((ZEN_KEY, GROQ_KEY, OPENROUTER_KEY)):
        raise WorkerError("No provider key configured in this repository (OpenCode, Groq, or OpenRouter).")
    message = "All configured providers failed. " + " | ".join(errors)[:900]
    if transient_errors:
        raise TransientWorkerError(message)
    raise WorkerError(message)


def finish(task: dict[str, Any], status: str, result: dict[str, Any]) -> None:
    relay("queue_ai_finish", {
        "ownerId": OWNER_ID,
        "id": task["id"],
        "status": status,
        "result": result,
    })


def run() -> int:
    if not OWNER_ID:
        raise WorkerError("Missing OFFICE_OWNER_USER_ID repository secret.")
    # Refuse to claim tasks until the relay config and owner scoping are present.
    claimed = relay("queue_ai_claim", {"ownerId": OWNER_ID, "limit": MAX_TASKS})
    tasks = claimed.get("tasks", [])
    if not isinstance(tasks, list):
        raise WorkerError("Relay returned an invalid AI task list.")
    print("AI tasks claimed: " + str(len(tasks)))
    succeeded = 0
    failed = 0
    for task in tasks:
        task_id = str(task.get("id") or "")
        if not task_id:
            failed += 1
            continue
        if int(task.get("attempts") or 1) > MAX_ATTEMPTS:
            finish(task, "failed", {
                "taskStatus": "failed",
                "error": "تجاوزت المهمة عدد محاولات التشغيل المسموح بها.",
                "completedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
            })
            failed += 1
            continue
        try:
            provider, model, text = run_model(task)
            finish(task, "done", {
                "taskStatus": "needs_review",
                "provider": provider,
                "model": model,
                "text": text,
                "completedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
                "note": "نتيجة مولّدة على GitHub Actions؛ تحتاج مراجعة المدير ولم يُنفّذ أي إجراء خارجي.",
            })
            succeeded += 1
            print("Task " + task_id + " produced a reviewable result via " + provider + "/" + model)
        except TransientWorkerError as exc:
            retryable = int(task.get("attempts") or 1) < MAX_ATTEMPTS
            try:
                finish(task, "pending" if retryable else "failed", {
                    "taskStatus": "failed",
                    "error": str(exc)[:900],
                    "completedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "note": "سيعاد المحاولة في تشغيل مجدول لاحق." if retryable else "انتهت محاولات إعادة التشغيل.",
                })
            except Exception as finish_error:
                print("Could not persist retry state for task " + task_id + ": " + str(finish_error)[:200])
            if retryable:
                print("Task " + task_id + " temporarily unavailable; returned to pending for retry.")
            else:
                failed += 1
                print("Task " + task_id + " exhausted retry attempts.")
        except Exception as exc:
            try:
                finish(task, "failed", {
                    "taskStatus": "failed",
                    "error": str(exc)[:900],
                    "completedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
                })
            except Exception as finish_error:
                print("Could not persist failure for task " + task_id + ": " + str(finish_error)[:200])
            failed += 1
            print("Task " + task_id + " failed: " + str(exc)[:250])
    print("Finished. Results ready for review: " + str(succeeded) + "; failed: " + str(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception as exc:
        print("Office AI worker error: " + str(exc)[:500], file=sys.stderr)
        sys.exit(1)
