# MDM1 Office AI Task Worker

This worker runs in the company's own `MD-automation` GitHub repository. It claims only the Google account UUID configured in `OFFICE_OWNER_USER_ID`, calls providers from this repository's Actions secrets, and writes a result back to the owner's Office queue.

## Required setup

1. Apply `supabase/migrations/008_office_ai_task_worker.sql` from `md1god/MDM1.org` in the existing Supabase project's SQL Editor.
2. Deploy the updated `office-relay` Edge Function from `md1god/MDM1.org`.
3. In this repository's Actions secrets/variables configure:
   - `OFFICE_RELAY_URL` — the deployed `office-relay` function URL.
   - `SUPABASE_PUBLISHABLE_KEY` (or `SUPABASE_ANON_KEY`) — the matching public key.
   - `OFFICE_AI_WORKER_SECRET` — a new dedicated secret; keep it separate from `OFFICE_QUEUE_SECRET`.
   - `OFFICE_OWNER_USER_ID` — the one Google-authenticated Supabase user UUID belonging to the company owner.
   - At least one provider key: `OPENCODE_API_KEY` (or existing `OPENCODE`), `GROQ_API_KEY`, or `OPENROUTER_API_KEY`.
4. In Supabase Edge Function Secrets, set `OFFICE_AI_WORKER_SECRET` to the same new secret from step 3, and set `OFFICE_AI_OWNER_USER_ID` to the same owner UUID. Keep `OFFICE_AI_WORKER_SECRET` separate from the deterministic queue's `OFFICE_QUEUE_SECRET`.
5. In this repo's Actions variables, set `OFFICE_AI_WORKER_ENABLED=true` only after steps 1–4 and the provider spending cap are configured.
6. In Office, sign in with the same Google account on each device and configure the encrypted Sync Secret in the local vault on both devices. Keep it identical; it is not sent to GitHub.

Never put provider keys in the browser's public config or Supabase Edge Function secrets. They are read only by this owner's GitHub Actions job.

## Runtime

- Schedule: every 30 minutes, plus manual `workflow_dispatch`.
- Maximum 1 AI task per run.
- Provider order: OpenCode Zen, then Groq, then OpenRouter.
- Model IDs are read from each provider's live `/models` catalog. The worker tries the OpenAI-compatible chat endpoint and falls through to another model/provider when unsupported.
- A generated result is returned as `needs_review`; it is never auto-approved, published, emailed, purchased, sold, or used to move money.
- The task title/description are stored in the private, RLS-protected `office_ai_task_queue` row. Do not submit passwords, API keys, wallet seed phrases, or sensitive customer/financial details as task descriptions.
- If all apps are closed, the GitHub scheduled worker can still run. Device sync and result display occur when the app is opened, signed in, unlocked, online, and able to poll Supabase.

The existing deterministic `office_task_queue` remains separate and is not modified by this AI worker.

## Cost guard

The scheduled worker is disabled until `OFFICE_AI_WORKER_ENABLED=true`; after enablement it handles at most one task per 30-minute run. OpenCode Zen is usage-based (not inherently free); set a spending cap in the provider account before enabling unattended jobs. The worker does not set or change billing limits.
