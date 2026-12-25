"""Entry point: python main.py

Daily flow: retry pending pages -> discover NEW opportunities -> plan the best one in Arabic ->
translate -> quality gate -> publish a real multilingual page on mdm1.org and verify it is live ->
promote it on the Telegram channel -> Arabic Telegram report to the owner.

Everything printed here goes to PUBLIC workflow logs, so only opaque ids are ever printed.
"""
import json
import os
import time
from pathlib import Path

import yaml

from agent import run
from builder import planner
from builder.planner import LLM_DOWN, LLMUnavailable, make_plan
from memory.ledger import Ledger, key_for, public_id
from notify import indexnow, social, stats, telegram
from privacy import identity_terms
from publish import app_page, mdm1_page, naming, site_record, tool_page
from publish.translate import translate_all

LEGACY_PLANNED = Path("memory/planned.json")
MAX_PLAN_FIXES = 2                                  # rewrites allowed for a plan the page gate rejected
FIXABLE_REJECTIONS = ("قصير جدًا", "بلا اسم مقترح", "اسم المشروع غير صالح")  # gate reasons a rewrite can cure


def migrate_legacy(ledger: Ledger) -> None:
    """Old memory/planned.json stored plain project names in a public repo: hash them, then delete it."""
    if LEGACY_PLANNED.exists():
        names = json.loads(LEGACY_PLANNED.read_text(encoding="utf-8")).keys()
        added = ledger.import_legacy_names(names)
        LEGACY_PLANNED.unlink()
        print(f"Ledger: migrated {added} legacy entries")


def announce(payload: dict, outcome: dict, config: dict) -> bool:
    """Promote a published page on the channel (sanitized text only)."""
    codes = ["ar"] + list((payload.get("translations") or {}).keys())
    indexnow.submit([outcome["url"]])
    return telegram.send_channel(telegram.promo_text(payload, outcome["url"], codes),
                                 config.get("telegram_report_channel", ""))


def retry_pending(ledger: Ledger, config: dict) -> list:
    """Pages whose publishing failed earlier (e.g. expired token). Returns (id, result) pairs."""
    results = []
    # Each stale page waits ~5 minutes for a live URL that never comes; 15 of them used 75 of the 170 job minutes
    # and the run was cancelled before it built a single app. Only a few per run.
    ready = [p for p in mdm1_page.load_pending() if site_record.product_exists(p["title"])]
    for payload in ready[: int(config.get("pending_per_run", 2))]:
        outcome = mdm1_page.publish(payload, mdm1_page.env_token())
        print(f"Pending {payload['id']}: {outcome['state']} {outcome['reason']}")
        if outcome["state"] == "published":
            if payload.get("ledger_key"):
                ledger.mark_published_key(payload["ledger_key"], outcome["url"])
            announce(payload, outcome, config)
            mdm1_page.drop_pending(payload["id"])
        results.append((payload["id"], outcome))
    return results


def plan_and_publish(best: dict, config: dict, ledger: Ledger):
    """Plan `best`, translate, gate, publish. Returns (plan_error, outcome, provider, payload, promo_sent)."""
    llm = config.get("llm", {})
    name = best["repo"]["full_name"]
    pub_id = public_id(name)
    # The site never makes a second page for the same scout_id. Without this check an old page was reported and
    # promoted as new, under a new name that the page itself does not carry.
    slug = mdm1_page.registry_slug(mdm1_page.env_token(), pub_id) if config.get("publish_pages", True) else ""
    if slug:
        url = f"{mdm1_page.SITE_URL}/pages/{slug}.html"
        print(f"Plan {pub_id}: already on the site ({url}) - skipped")
        ledger.mark_published(name, url)
        ledger.save()
        return None, {"state": "duplicate", "url": url, "reason": ""}, None, None, False
    try:
        plan_md = make_plan(best, llm)
    except Exception as exc:
        print(f"Plan {pub_id}: failed ({str(exc)[:200]})")
        return str(exc), None, None, None, False
    provider = make_plan.used
    terms = identity_terms(best["repo"])
    payload = None
    try:   # name review before publishing: approve or replace the proposed name with a short unique English one
        plan_md = mdm1_page.apply_brand(plan_md, pub_id, planner.complete, llm)
    except Exception as exc:
        print(f"Plan {pub_id}: name review skipped ({str(exc)[:100]})")
    for fix in range(MAX_PLAN_FIXES + 1):
        try:
            payload = mdm1_page.build_payload(plan_md, pub_id, terms, key_for(name))
            break
        except mdm1_page.PageRejected as exc:
            reason = str(exc)
            curable = any(k in reason for k in FIXABLE_REJECTIONS)
            if fix < MAX_PLAN_FIXES and curable:
                print(f"Plan {pub_id}: page rejected ({reason}) - asking the model to rewrite it (try {fix + 1})")
                try:
                    plan_md = planner.expand_plan(plan_md, reason, llm)
                    provider = planner.complete.used or provider
                    continue
                except Exception as exc2:
                    print(f"Plan {pub_id}: rewrite failed ({str(exc2)[:120]})")
            print(f"Plan {pub_id}: page rejected - {reason}")
            return None, {"state": "failed", "url": "", "reason": f"رُفضت الصفحة: {reason}"}, provider, None, False
    if not config.get("publish_pages", True):
        # Publishing is paused until a COMPLETE project exists: the plan goes to the owner only.
        sent = telegram.send_private(f"📝 خطة جاهزة للمراجعة — فرصة {pub_id}\n\n{plan_md[:3400]}") or telegram.send(f"📝 خطة جاهزة — فرصة {pub_id}\n\n{payload['body'][:3400]}", config.get("telegram_report_channel", ""))
        state = "held" if sent else "held_unsent"       # unsent -> not marked examined, retried next run
        return None, {"state": state, "url": "", "reason": ""}, provider, payload, False
    payload["translations"] = translate_all(payload, terms, llm, config.get("page_languages", []),
                                            budget=config.get("translate_budget_seconds", 900))
    outcome = mdm1_page.publish(payload, mdm1_page.env_token())
    print(f"Publish {pub_id}: {outcome['state']} {outcome['reason']}")
    promo_sent = False
    if outcome["state"] == "published":
        ledger.mark_published(name, outcome["url"])
        ledger.save()
        promo_sent = announce(payload, outcome, config)
    else:
        mdm1_page.save_pending(payload)          # sanitized text only; retried next run
    return None, outcome, provider, payload, promo_sent


def build_tools(config: dict, ledger: Ledger):
    """Several tools per run (search-demand driven); stops at the first failure."""
    blocks = []
    for _ in range(config.get("tools_per_run", 4)):
        b = build_tool(config, ledger)
        blocks.append(b)
        if not b.startswith("🛠️ أداة اليوم نُشرت"):
            break
    return "\n\n".join(blocks)


def build_tool(config: dict, ledger: Ledger):
    """One real free tool per call -> mdm1.org/tools (search traffic + ads). Returns a report block or ''."""
    if not config.get("publish_tools", True):
        return ""
    idea = tool_page.pick_idea(ledger, config.get("llm", {}), time.time() + 300)
    if not idea:
        return "🛠️ الأدوات: لا أفكار جديدة الآن (تعذّر جلب إشارات الطلب أو ردّ النموذج)؛ ستُعاد المحاولة في التشغيل القادم."
    slug, text = idea
    deadline = time.time() + config.get("tool_budget_seconds", 600)
    spec, provider, why = tool_page.build(config.get("llm", {}), slug, text, deadline=deadline)
    if not spec:
        print(f"Tool {slug}: build failed ({why[:120]})")
        return f"🛠️ أداة اليوم لم تُبنَ: {why[:120]}\nستُعاد المحاولة في التشغيل القادم."
    outcome = tool_page.publish(spec, mdm1_page.env_token())
    print(f"Tool {slug}: {outcome['state']} {outcome['reason']}")
    if outcome["state"] != "published":
        return f"🛠️ أداة اليوم ({spec['h1']}) لم تُنشر: {outcome['reason']}"
    ledger.mark_examined("tool:" + slug, "tool-published")
    ledger.save()
    promo = (f"🛠️ أداة مجانية جديدة: {telegram._no_lang_label(spec['h1'])} — {naming.expansion(spec['slug'])}\n{telegram._no_lang_label(spec['description'])}\n\n🔗 {outcome['url']}\n\n" + indexnow.hashtags(spec["h1"], extra=("أدوات_مجانية",)))
    indexnow.submit([outcome["url"]])
    sent = telegram.send_channel(promo, config.get("telegram_report_channel", ""))
    telegram.send(f"✅ نُشرت الآن: {spec['h1']}\n{outcome['url']}", config.get("telegram_report_channel", ""))
    nets = social.announce(f"🛠️ أداة مجانية جديدة: {spec['h1']} — {spec['description']}", outcome["url"])
    return (f"🛠️ أداة اليوم نُشرت: {spec['h1']}\n{outcome['url']}\nالترويج: قناة تليجرام "
            f"{'✅' if sent else '⚠️'}" + (f" + {', '.join(nets)} ✅" if nets else " (لا حسابات اجتماعية مربوطة بعد)"))


def _one_app(config, ledger, slug, text, source):
    """Build -> test -> publish -> promote ONE app. Returns (report line, published?)."""
    deadline = time.time() + config.get("app_budget_seconds", 1200)
    reviewer = None
    if config.get("visual_review", True) and os.getenv("SITE_DIR"):
        from review import visual
        reviewer = lambda spec, idea: visual.review(spec, idea, os.environ["SITE_DIR"])
    spec, provider, why = app_page.build(config.get("llm", {}), slug, text, deadline=deadline, reviewer=reviewer)
    if not spec:
        print(f"App {slug}: build failed ({why[:120]}) [model: {provider}]")
        if why.startswith(LLM_DOWN):          # providers were down: nothing wrong with the idea itself
            return f"📱 {slug} لم يُبنَ: مزودو الـLLM غير متاحين الآن — ستُعاد المحاولة في التشغيل القادم", None
        return f"📱 {slug} لم يُبنَ: {why[:120]}", False
    outcome = app_page.publish(spec, mdm1_page.env_token())
    print(f"App {slug}: {outcome['state']} {outcome['reason']}")
    if outcome["state"] != "published":
        return f"📱 {spec['h1'][:40]} لم يُنشر: {outcome['reason']}", False
    ledger.mark_examined("app:" + slug, "app-published")
    ledger.save()
    promo = f"📱 تطبيق مجاني جديد: {spec['h1']} — {naming.expansion(spec['slug'])}\n{spec['description']}\n\n🔗 {outcome['url']}\n\n" + indexnow.hashtags(spec["h1"], extra=("تطبيقات_مجانية",))
    indexnow.submit([outcome["url"]])
    sent = telegram.send_channel(promo, config.get("telegram_report_channel", ""))
    telegram.send(f"✅ نُشر الآن: {spec['h1']}\n{outcome['url']}", config.get("telegram_report_channel", ""))
    nets = social.announce(f"📱 تطبيق مجاني جديد: {spec['h1']} — {spec['description']}", outcome["url"])
    return (f"📱 نُشر: {spec['h1']} ({source})\n{outcome['url']}\nالترويج: تليجرام {'✅' if sent else '⚠️'}"
            + (f" + {', '.join(nets)} ✅" if nets else "")), True


def build_apps(config: dict, ledger: Ledger, opportunities: list):
    """Every app that is built AND passes the site's browser test is published immediately - no daily cap.
    Ideas come first from the scanned opportunities (the user need they serve), then from the curated list."""
    if not config.get("publish_apps", True):
        return ""
    llm = config.get("llm", {})
    want = int(config.get("apps_per_run", 3))
    end = time.time() + config.get("apps_budget_seconds", 4800)
    lines, done, tried_opps = [], 0, 0
    pool = [o for o in opportunities if "builder" in o]
    while done < want and time.time() < end:
        slug = text = None
        source = "فكرة جاهزة"
        for pslug, ptext in app_page.IDEAS[:2]:       # the two plan-derived projects go first, once each
            if pslug not in naming.existing_slugs() and not ledger.is_known("app:" + pslug):
                slug, text, source = pslug, ptext, "مشروع من خططك"
                break
        while not slug and pool and tried_opps < config.get("app_idea_attempts", 8) and not slug:
            opp = pool.pop(0)
            tried_opps += 1
            try:
                found = app_page.idea_from_opportunity(llm, opp, identity_terms(opp["repo"]), end)
            except LLMUnavailable:
                lines.append("📱 توقف بناء التطبيقات: مزودو الـLLM غير متاحين الآن — ستُعاد المحاولة في التشغيل القادم.")
                return "\n".join(lines)               # the opportunity stays unexamined for the plan phase
            ledger.mark_examined(opp["repo"]["full_name"], "app-idea")
            if found and not ledger.is_known("app:" + found[0]):
                slug, text = found
                source = f"فرصة {public_id(opp['repo']['full_name'])}"
        if not slug:
            curated = app_page.pick_idea(ledger)
            if not curated:
                lines.append("📱 انتهت قائمة الأفكار الجاهزة ولا فرص جديدة مناسبة.")
                break
            slug, text = curated
        line, ok = _one_app(config, ledger, slug, text, source)
        lines.append(line)
        if ok is None:                                 # outage: keep the idea for next run, stop wasting the budget
            break
        if not ok:
            ledger.mark_examined("app:" + slug, "app-failed")      # do not loop on one failing idea
        else:
            done += 1
    return "\n".join(lines)


def private_details(top: list, best) -> str:
    """id -> source mapping. Sent ONLY to a private chat; never printed or committed."""
    lines = ["MD1 Scout - تفاصيل المصدر (سري، لك فقط)"]
    for o in top:
        r = o["repo"]
        mark = " ← الخطة" if best and r["full_name"] == best["repo"]["full_name"] else ""
        lines.append(f"فرصة {public_id(r['full_name'])}: {r['full_name']}\n{r['url']}{mark}")
    return "\n\n".join(lines)


SWEEP_TOPICS = """education games music video photo design finance health fitness food travel maps weather news chat social
email calendar notes todo kanban crm erp invoice accounting ecommerce marketplace booking hotel restaurant delivery logistics
real-estate cars jobs recruiting hr legal insurance banking crypto payments blockchain nft iot robotics drones 3d cad printing
audio podcast streaming ebook reader translation speech ocr vision chatbot llm agents search analytics dashboard monitoring
devops cicd security password vpn privacy browser extension editor ide terminal cli database api sdk cms blog wiki forum community
survey forms quiz flashcards language-learning kids parenting pets gardening agriculture energy climate science math physics
astronomy chemistry biology medicine pharmacy telemedicine mental-health meditation sleep sports football basketball esports
fashion beauty art drawing animation comics film photography camera screen-recorder remote-desktop file-manager backup cloud
storage sync clipboard launcher automation workflow no-code low-code scraping crawler rss newsletter seo ads affiliate""".split()


def add_sweep(config: dict) -> None:
    """No fixed category list: every run also sweeps a rotating slice of ~170 topics from every field."""
    n = int(config.get("sweep_per_run", 14))
    start = (int(time.time() // (6 * 3600)) * n) % len(SWEEP_TOPICS)
    cats = config.setdefault("categories", {})
    for i in range(n):
        t = SWEEP_TOPICS[(start + i) % len(SWEEP_TOPICS)]
        cats["topic_" + t] = {"query": f"topic:{t} stars:>150"}


def main():
    with open("config.yaml", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    add_sweep(config)
    ledger = Ledger()
    migrate_legacy(ledger)
    retried = retry_pending(ledger, config) if config.get("publish_pages", True) else []

    opportunities, report = run(config, ledger)
    print(f"dry_run={config['dry_run']} | new_opportunities={report['total']}")
    for o in opportunities[:10]:
        r, a = o["repo"], o["analysis"]
        print(f"{a['score']:5} | {o['mode']:16} | {public_id(r['full_name'])} | {r['category']}")
    print("Advice:", report["advice"])

    tool_block = "\n\n".join(b for b in (build_apps(config, ledger, opportunities), build_tools(config, ledger)) if b)
    best = next((o for o in opportunities if "builder" in o), None)
    plan_error = outcome = provider = payload = None
    promo_sent = False
    if best:
        plan_error, outcome, provider, payload, promo_sent = plan_and_publish(best, config, ledger)
    else:
        print("Plan: no NEW opportunity passed the build threshold")

    extra_lines = []
    plans_end = time.time() + config.get("plans_budget_seconds", 3000)
    others = [o for o in opportunities if "builder" in o and o is not best][: max(0, int(config.get("plans_per_run", 4)) - 1)]
    for o in others:                                  # every opportunity that passed is published - no hidden cap
        if time.time() > plans_end:
            break
        err, oc, _prov, pl, _sent = plan_and_publish(o, config, ledger)
        if oc and oc["state"] == "published":
            ledger.mark_examined(o["repo"]["full_name"], "planned")
            extra_lines.append(f"📝 خطة إضافية نُشرت: {pl['title']}\n{oc['url']}")
            telegram.send(f"✅ نُشرت الآن: {pl['title']}\n{oc['url']}", config.get("telegram_report_channel", ""))
        elif err or (oc and oc["state"] == "failed"):
            if err and err.startswith("no LLM provider succeeded"):
                extra_lines.append("📝 توقفت الخطط الإضافية: كل مزودي الـLLM فشلوا — ستُعاد المحاولة في التشغيل القادم.")
                break                                  # every remaining plan would fail the same way
            extra_lines.append(f"📝 خطة لم تكتمل ({public_id(o['repo']['full_name'])}): {(err or oc['reason'])[:100]}")
    if extra_lines:
        tool_block = (tool_block + "\n\n" if tool_block else "") + "\n".join(extra_lines)

    planned = best if best and not plan_error and not (outcome and outcome["state"] == "held_unsent") else None
    page = ({"title": payload["title"], "languages": ["ar"] + list(payload["translations"])}
            if payload and outcome and not outcome["state"].startswith("held") else None)
    text = telegram.daily_report(config, opportunities, report,
                                 public_id(best["repo"]["full_name"]) if best and not plan_error else None,
                                 provider, plan_error, outcome, page, promo_sent, retried)
    if tool_block:
        text += "\n\n" + tool_block
    delivered = telegram.send(channel=config.get("telegram_report_channel", ""), text=text)
    top = opportunities[:3]
    if delivered:
        telegram.send_private(private_details(top, planned))
        for o in top:                              # level 1: what was shown is never shown again
            if best and o is best and not planned:
                continue                           # a failed plan is retried tomorrow
            ledger.mark_examined(o["repo"]["full_name"])
    if planned:
        ledger.mark_examined(planned["repo"]["full_name"], "planned")
    ledger.save()
    if stats.due():
        round_info = {"plans": (1 if planned and outcome and outcome["state"] == "published" else 0)
                        + sum(1 for l in extra_lines if l.startswith("📝 خطة إضافية نُشرت")),
               "apps": tool_block.count("📱 نُشر:"), "tools": tool_block.count("🛠️ أداة اليوم نُشرت"),
               "waiting": max(0, len([o for o in opportunities if "builder" in o]) - 1 - len(others)),
               "social": bool(os.getenv("BSKY_HANDLE") or os.getenv("MASTODON_ACCESS_TOKEN"))}
        telegram.send(channel=config.get("telegram_report_channel", ""), text=stats.message(ledger, report, round_info))


if __name__ == "__main__":
    main()
