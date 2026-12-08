# MD-automation

مركز الأتمتة المشترك لمشاريع MD1 (`MD1usd.com`, `MDM1.org`, وأي ريبو تاني تابع). الريبو ده مالوش واجهة أو موقع خاص بيه — دوره إنه يوفر workflows قابلة لإعادة الاستخدام (reusable workflows) وسكريبتات نمو/نشر يستدعيها ريبوهات المواقع بدل ما كل ريبو يكرر نفس الكود.

## بنية الريبو

```
.github/workflows/     Actions workflows — القابلة للاستدعاء (reusable-*.yml) وغير القابلة
growth-engines/         سكريبتات Python لتوليد ومتابعة خطط النمو والانتشار
page-generator/         مولّد صفحات HTML تلقائي (build-pages.js) + مكتبة محتوى + الصفحات الناتجة
social/                 بوت تليجرام للنشر التلقائي + إحصائيات النشر
```

## الـ Workflows

### قابلة لإعادة الاستخدام (يتم استدعاؤها من ريبوهات تانية عبر `uses:`)

| الملف | وظيفته |
|---|---|
| `reusable-build.yml` | يبني أي مشروع Node (يكتشف package.json تلقائيًا، فيه إعادة محاولة عند فشل التثبيت أو البناء) |
| `reusable-deploy.yml` | يبني وينشر مشروع على GitHub Pages |
| `reusable-deploy-static.yml` | ينشر مجلد ثابت (بدون build) على GitHub Pages |
| `reusable-content-check.yml` | يفحص وجود وحجم ملفات مطلوبة (مثلاً `dist/index.html`) بعد البناء، ويفتح Issue لو في نقص |
| `reusable-watchdog.yml` | يراقب آخر تشغيل لـ workflow معيّن في نفس الريبو، ويفتح Issue لو فشل أو توقف لمدة طويلة |
| `reusable-autofix.yml` | محاولة إصلاح تلقائي (إعادة توليد lockfile + retry build) عند فشل بناء، بيتفعّل من Issue بعلامة `build-failed` |
| `reusable-publish.yml` | ينشر أقدم رسالة من طابور محتوى (`content-queue/`) على تليجرام |

### تشغيلية (لها trigger خاص بيها، بتستدعي reusable workflows فوق)

| الملف | يشتغل إمتى | بيستدعي |
|---|---|---|
| `build.yml` | عند push/PR على main | `reusable-build.yml` |
| `auto-fix.yml` | عند فتح/تصنيف Issue بعلامة `build-failed`، بعد التحقق من صلاحيات المستخدم | `reusable-autofix.yml` |
| `publish.yml` | يدويًا | `reusable-publish.yml` |
| `pipeline.yml` | كل 6 ساعات | يفحص بناء ريبوهات المواقع الأخرى (ريبوهات عامة، من غير توكن)، ثم يشغّل `publish.yml` لو كل حاجة تمام |

> `reusable-deploy.yml` و`reusable-deploy-static.yml` و`reusable-watchdog.yml` مخصصة للاستدعاء من ريبوهات المواقع نفسها (لكل موقع `deploy.yml` خاص بيه)، مفيش `deploy.yml` في الريبو ده.

### مستقلة (منطقها بالكامل جوه الملف، من غير استدعاء)

| الملف | وظيفته |
|---|---|
| `Security-Audit.yml` | فحص أمني يومي: `cargo audit` للـ Rust و`slither` للـ Solidity |
| `generate-pages.yml` | كل ساعة، يولّد صفحة جديدة عبر `page-generator/build-pages.js` ويعمل commit/push للنتيجة |
| `telegram-publish.yml` | نشر يومي مجدول على تليجرام عبر `social/telegram/bot.py` |
| `research.yml` | كل ساعة: وكلاء بحث (`md1_global_agent/agents/runner.py`) يكتبوا نتايجهم في `research/*.json`. كل مهمة لها ميزانية 20 دقيقة وكل خطوة لها timeout خاص |
| `md1-global-scout.yml` | كل 3 ساعات: MD1 Global Scout (تفاصيله في آخر الملف) |

كل الـ workflows اللي بتعمل push على `main` (الصفحات، البحث، السكاوت، تليجرام) بتعمل `pull --rebase` وإعادة محاولة لو حصل تزاحم بينهم.

## استخدام الـ reusable workflows من ريبو تاني

```yaml
jobs:
  check:
    uses: md1god/MD-automation/.github/workflows/reusable-content-check.yml@main
    with:
      required-files: |
        dist/index.html
        dist/404.html
      min-bytes: '400'
```

الاستدعاء بيكون دايمًا بـ `@main` (مش commit SHA ثابت) عشان يستفيد أي ريبو مستدعي من آخر تحديث في الـ reusable workflow من غير ما يحتاج يعرف الـ SHA الجديد كل مرة.

## الـ Secrets المطلوبة

| الاسم | مستخدم في |
|---|---|
| `SITES_PAT` | `md1-global-scout.yml` فقط — checkout لموقع `mdm1.org` وتشغيل نشر الصفحات (`pipeline.yml` مبقاش بيستخدمه لأن الريبوهات عامة) |
| `BOT_TOKEN`, `CHAT_ID` | `publish.yml` → `reusable-publish.yml` — بوت تليجرام لنشر طابور المحتوى (الـ workflow بيفشل لو تليجرام رفض الرسالة، ومبينقلش الملف لـ `published/` إلا بعد قبولها) |
| `TELEGRAM_BOT_TOKEN` | `telegram-publish.yml` — بوت تليجرام للنشر اليومي المجدول |

لازم تتأكد إن دول موجودين فعليًا في `Settings → Secrets and variables → Actions` قبل ما تعتمد على أي workflow بيستخدمهم.

## التحقق المحلي قبل التشغيل

```bash
python -m pip install -r md1_global_agent/requirements.txt
python -m compileall -q md1_global_agent growth-engines social
node --check page-generator/build-pages.js
```

## MD1 Global Scout — نشر فعلي متعدد اللغات

التشغيل اليومي (`md1-global-scout.yml`):

1. يبحث عن فرص **جديدة فقط** (يتخطى كل ما فُحص أو نُشر سابقًا ويتصفح صفحات بحث أعمق).
2. يكتب خطة عربية للأفضل بدون ذكر اسم المصدر أو رابطه.
3. يترجمها إلى 9 لغات (`page_languages` في `config.yaml`) بالنماذج المجانية؛ أي لغة تفشل تُتخطى فقط.
4. بوابات جودة وخصوصية (تسريب المصدر، الطول، اللغة، الكود الضار) ثم يشغّل workflow `generate-pages.yml` في `MDM1.org`.
5. لا يعتبر النشر ناجحًا إلا بعد نجاح الـ workflow **وفتح الرابط الحي** والعثور على عنوان الصفحة فيه.
6. ترويج تلقائي في قناة تليجرام (عربي + إنجليزي + رابط)، وتقرير عربي لك يذكر ما نُشر وروابطه ولغاته.
7. تفاصيل المصدر (المعرّف ← الاسم) تصلك **في رسالة خاصة فقط**، ولا تُطبع في السجلات ولا تُحفظ في الريبو.

صفحات الموقع تفتح بلغة جهاز الزائر (`navigator.languages`) مع زر 🌐 لتغيير اللغة، وتتذكر اختياره.
اللغة غير المدعومة تعرض الإنجليزية.

### منع التكرار (مستويان)

`md1_global_agent/memory/ledger.json` يحفظ **هاشات مفتاحية** فقط (لا أسماء):
- **مفحوصة**: ما ظهر في تقرير أو خُطّط لا يظهر مرة أخرى.
- **منشورة**: ما نُشر له صفحة لا يُنشر ثانيةً (والموقع نفسه يرفض نفس `scout_id` مرتين).

سر اختياري `LEDGER_SALT`: اضبطه مرة واحدة ولا تغيّره لاحقًا.

الصفحات التي فشل نشرها (مثل انتهاء `SITES_PAT`) تُحفظ منقّحة في `memory/pending/` وتُعاد محاولتها تلقائيًا.

### الأسرار المطلوبة لهذا الـ workflow

| الاسم | الاستخدام |
|---|---|
| `SITES_PAT` | توكن بصلاحية **Actions: write + Contents: write** على `MDM1.org` (لتشغيل الـ workflow وقراءة السجل) |
| `BOT_TOKEN` / `TELEGRAM_BOT_TOKEN`, `CHAT_ID` | تقرير تليجرام والترويج في القناة (البوت يجب أن يكون مشرفًا في القناة) |
| `GROQ_API_KEY` / `OPENCODE_API_KEY` / `API_KEYS` | نماذج الخطة والترجمة |
| `LEDGER_SALT` (اختياري) | تقوية هاش سجل منع التكرار |

إعادة بناء كود مشاريع خارجية ليست مفعّلة تلقائيًا: الوكيل يولد خطة فقط ولا يشغّل كودًا غير موثوق داخل GitHub Actions.


## My-imagination workflow validation note — 2026-12-08

The `my-imagination-cycle.yml` workflow now captures the CLI output and handles the Rust episode ledger's intentional duplicate suppression for identical `offline-discovery` cycles. The validator accepts that fallback only when the exact deduplication message is present, the cycle command exits successfully, the cycle counter advances exactly once, and a previous offline-discovery episode exists. It does not weaken evidence provenance, quotation matching, semantic-verifier, experiment, backup, or secret-scanning checks. OpenRouter HTTP 429/free-model quota exhaustion remains an expected provider limitation; offline cycles are operational continuity and are never reported as externally sourced research.


## Post-repair verification — 2026-12-08

Companion workflow run #38 completed successfully: Rust build, organism cycle, state validation, and persistence all passed. The cycle was `offline-discovery` because OpenRouter returned HTTP 429 with the daily free-model quota exhausted; no external research evidence is claimed. The validated state contained 8 cycles, 16 episodes, 19 knowledge records, and 6 workspace decisions. The temporary push-only smoke-test trigger has been removed; the workflow is back to scheduled and manual-dispatch triggers. Run #38 did not execute the worker batch because it was a push smoke test. The exact duplicate-offline fallback still needs a dedicated test because #38 followed the normal offline-discovery path.


## Worker-ledger validation — 2026-12-08

The research workflow now rejects duplicate agent IDs within a batch and independently checks every `ok` record for non-empty model/provider identity plus the worker JSON contract (`claim`, `risk`, and `next_action` as non-empty strings; `evidence_needed` as an array of non-empty strings). These checks establish operational record integrity only, not factual correctness. The Rust runtime applies the same strict schema gate before marking a worker response `ok`.


The resumable worker scheduler now prioritizes agents with no prior attempt for the selected goal before retrying failed/cancelled workers. This prevents a persistent provider quota outage in the first batch from starving later agent IDs. The first pass advances through all 99 roles; retries begin once every role has been attempted at least once.


## Manual worker-batch default — 2026-12-08

The `workflow_dispatch` input `run_agents` is enabled by default. The workflow now treats an omitted/empty input as enabled and skips the 20-worker batch only when the caller explicitly selects `false`. The same condition is used by the ledger validator, so a default manual dispatch cannot silently skip both execution and validation. This repairs a real run-39 observation: the research cycle and state persistence succeeded, but both worker steps were skipped. The cycle itself was `offline-discovery` after OpenRouter returned HTTP 429 (`free-models-per-day`, remaining=0); it created no externally sourced evidence. The workflow edit is committed to `main`; post-change Actions verification is still pending.

### Worker batch timeout and quota handling

The daily worker job has a 12-minute step limit, a 660-second shared queue deadline, and a 150-second per-provider-call timeout. This separation prevents a single 90-second batch deadline from cancelling the remaining queue while still bounding each OpenCode call. My-imagination now trips a shared circuit breaker when a worker reports an explicit daily free-tier quota exhaustion; queued tasks are checkpointed as cancelled rather than repeatedly calling an exhausted provider. The workflow may still finish successfully with zero successful workers when the ledger is valid; inspect the success/error/cancelled counts before interpreting a green run as useful model work.


### Prediction ledger persistence

The research runner now validates and persists organism/predictions.jsonl alongside the other organism state. Each record must have a unique positive cycle number, a finite probability in [0,1], a boolean observed outcome, and a non-negative history length. The file remains optional for offline cycles that have not produced a cloud forecast yet; when present, it is size-bounded and checked for malformed records before persistence.
