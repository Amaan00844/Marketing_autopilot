# BUILD_LOG — Project 01: Marketing Autopilot (Millet Mama)

## 1. The Problem & Who I Designed For
**Millet Mama** is a 6-person Pune startup selling millet snacks. Founder Priya (an ex-dietitian) is the content bottleneck—Instagram went quiet for 3 weeks, LinkedIn has 11 posts total, and the 2,300-person email list hasn't received a newsletter since Diwali. With a total software + AI budget under ₹5,000/month, they need marketing that runs on autopilot: topic -> on-brand draft -> quick review (or auto-approve for low-risk posts) -> reliable scheduled publishing -> performance & failure visibility.

## 2. System Architecture & Data Flow
```
  [30 Topics + 5 Pillars + 8 Products] ──▶ [AI Generator (Gemini/OpenAI HTTP + Fallback)]
                                                       │
                                                       ▼
  [Founder UI (static/index.html)] ◀──▶ [Brand Guardrails Engine (brand_voice.md)]
         │                                             │
         ▼                                             ▼
  [Approval Queue / Auto-Approve] ──────▶ [SQLite DB (posts, logs, alerts)]
                                                       │
                                                       ▼
                                          [Async Scheduler Loop (10s)]
                                            ├─ Atomic DB lock (never posts twice)
                                            ├─ Exponential backoff retries (30s/120s/300s)
                                            └─ Official APIs: Telegram, Discord, Resend, LinkedIn
```

- **Backend**: FastAPI (`backend/main.py`), `asyncio` background scheduler (`backend/scheduler.py`), deterministic brand guardrail engine (`backend/guardrails.py`), AI generator (`backend/generator.py`), and official HTTP API publishers (`backend/publishers.py`).
- **Database**: SQLite (`autopilot.db` with WAL mode) pre-seeded from `data/*.csv`.
- **Frontend**: Founder-friendly 4-tab console (`static/index.html`): Calendar, Generate & Schedule, Queue & Logs, Analytics & Channels.

## 3. Key Decisions & Trade-offs
1. **Channels (Telegram Bot API + Discord Webhook + Resend Email + LinkedIn API)**: Meta's Instagram Graph API requires a Facebook Business Page + App Review, which blocks quick test setups. Telegram Bot API and Discord Webhooks are official HTTP APIs that spin up in 2 minutes on free test accounts, and Resend + LinkedIn adapters are wired in cleanly via env vars.
2. **Deterministic Guardrails on top of LLM**: LLMs occasionally slip in words like "guilt-free" or "weight loss" even when prompted not to. `guardrails.py` runs deterministically at generation, edit, approval, AND right before publishing so a hard-rule violation can **never** go live.
3. **Atomic DB Lock for Idempotency**: Before calling any external API, the scheduler executes `UPDATE posts SET status = 'PUBLISHING', publish_lock_id = ? WHERE id = ? AND external_post_id IS NULL AND status IN ('APPROVED', 'RETRY_WAIT')`. Even if two workers tick at the exact same millisecond, a post can never be published twice.

## 4. Cases Handled
- **Hard Brand Rules**: Blocks medical/disease claims (`cure`, `diabetes`, `PCOS`, `weight loss`), `"sugar-free"` on jaggery/cane-sugar products, and banned buzzwords (`guilt-free`, `superfood`, `miracle`, `detox`, `clean eating`).
- **Channel Formatting**: Email subjects `<50` chars, LinkedIn 120–250 words without Hinglish, Instagram `<150` words with 3–5 hashtags, max 2 emojis, no ALL CAPS shouting.
- **Risk-Based Approval**: `Millet 101` and `Snack moments` with 0 guardrail warnings auto-approve when enabled; `Offers and launches` and `Founder journey` always require founder sign-off.
- **Failure Modes**: `401` expired/revoked token immediately marks `FAILED` and raises a banner alert; `503`/`429` transient errors retry up to 3 times with exponential backoff (`30s`, `120s`, `300s`). Built-in "Simulate 401 / 503" channel toggles make testing effortless.

## 5. What Didn't Work & Where I Corrected the AI
- Early prompt drafts for LinkedIn occasionally included Hinglish phrases ("ka scene sorted") that `brand_voice.md` reserves for Instagram/WhatsApp. Added explicit channel-level Hinglish checks in `guardrails.py` and reinforced it in `BRAND_SYSTEM_PROMPT`.

## 6. What's Missing / Fragile & What I'd Do Next
- Add image generation/upload + Meta App Review for live Instagram Graph API publishing.
- Pull live engagement metrics (views/reactions) back from Telegram/LinkedIn APIs on a cron instead of static/manual counters.
- Add founder login (magic link or Basic Auth) before production use.

## 7. Rough Running Cost
- **~₹0–₹150 / month**: Free-tier Render/Railway hosting + Gemini 2.5 Flash free tier (or ~₹50/mo for ~100 posts) + Telegram/Discord/Resend free tiers. Well under Millet Mama's ₹5,000/month budget.
