"""FastAPI backend for Project 01: Millet Mama Marketing Autopilot."""
import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.db import get_conn, init_db, now_ist_iso
from backend.generator import generate_post_content
from backend.guardrails import check_brand_guardrails
from backend.scheduler import process_due_posts, scheduler_loop

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


def _load_dotenv() -> None:
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


@asynccontextmanager
async def lifespan(app: FastAPI):
    _load_dotenv()
    init_db()
    stop_event = asyncio.Event()
    task = asyncio.create_task(scheduler_loop(stop_event, interval_seconds=10))
    try:
        yield
    finally:
        stop_event.set()
        task.cancel()


app = FastAPI(title="Millet Mama Marketing Autopilot", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class TopicCreate(BaseModel):
    pillar: str
    topic: str


class GenerateRequest(BaseModel):
    topic_id: Optional[str] = None
    topic: str
    pillar: str
    channels: List[str]
    product_sku: Optional[str] = None
    scheduled_for: str


class PostUpdate(BaseModel):
    subject: Optional[str] = None
    content: Optional[str] = None
    scheduled_for: Optional[str] = None


class ChannelSettingUpdate(BaseModel):
    enabled: Optional[bool] = None
    auto_approve_low_risk: Optional[bool] = None
    simulate_error: Optional[str] = None


class CopilotRequest(BaseModel):
    prompt: str
    scheduled_for: Optional[str] = None


@app.get("/")
def serve_index():
    idx = STATIC_DIR / "index.html"
    if not idx.exists():
        raise HTTPException(status_code=404, detail="Frontend not found")
    return FileResponse(idx)


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "time": now_ist_iso()}


@app.get("/api/bootstrap")
def api_bootstrap() -> Dict[str, Any]:
    with get_conn() as conn:
        pillars = [dict(r) for r in conn.execute("SELECT * FROM pillars").fetchall()]
        products = [dict(r) for r in conn.execute("SELECT * FROM products").fetchall()]
        topics = [dict(r) for r in conn.execute("SELECT * FROM topics ORDER BY topic_id DESC").fetchall()]
        channels = [dict(r) for r in conn.execute("SELECT * FROM channel_settings").fetchall()]
        for ch in channels:
            ch["configured"] = _is_channel_configured(ch["channel"])
    ai_prov = "template-fallback"
    if os.environ.get("NVIDIA_API_KEY"):
        ai_prov = f"nvidia/{os.environ.get('NVIDIA_LLM_MODEL', 'minimaxai/minimax-m3.1-flash')}"
    elif os.environ.get("GEMINI_API_KEY"):
        ai_prov = "gemini"
    elif os.environ.get("OPENAI_API_KEY"):
        ai_prov = "openai"

    return {
        "pillars": pillars,
        "products": products,
        "topics": topics,
        "channels": channels,
        "ai_provider": ai_prov,
    }


def _is_channel_configured(channel: str) -> bool:
    if channel == "telegram":
        return bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))
    if channel == "discord":
        return bool(os.environ.get("DISCORD_WEBHOOK_URL"))
    if channel == "email":
        return bool(os.environ.get("RESEND_API_KEY") and os.environ.get("EMAIL_TEST_RECIPIENT"))
    if channel == "linkedin":
        return bool(os.environ.get("LINKEDIN_ACCESS_TOKEN") and os.environ.get("LINKEDIN_AUTHOR_URN"))
    return False


@app.post("/api/topics")
def api_create_topic(req: TopicCreate) -> Dict[str, Any]:
    ts = now_ist_iso()
    with get_conn() as conn:
        count = conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0] + 1
        tid = f"T{count:02d}"
        while conn.execute("SELECT 1 FROM topics WHERE topic_id = ?", (tid,)).fetchone():
            count += 1
            tid = f"T{count:02d}"
        conn.execute(
            "INSERT INTO topics (topic_id, pillar, topic, status, created_at) VALUES (?, ?, ?, 'BACKLOG', ?)",
            (tid, req.pillar, req.topic.strip(), ts),
        )
    return {"topic_id": tid, "pillar": req.pillar, "topic": req.topic.strip(), "status": "BACKLOG"}


@app.post("/api/generate")
async def api_generate(req: GenerateRequest) -> Dict[str, Any]:
    product = None
    sweetened_with = ""
    with get_conn() as conn:
        if req.product_sku:
            row = conn.execute("SELECT * FROM products WHERE sku = ?", (req.product_sku,)).fetchone()
            if row:
                product = dict(row)
                sweetened_with = product["sweetened_with"]

    gens = await asyncio.gather(
        *[
            generate_post_content(
                topic=req.topic,
                pillar=req.pillar,
                channel=ch,
                product=product,
            )
            for ch in req.channels
        ]
    )

    created_posts = []
    for ch, gen in zip(req.channels, gens):
        guard = check_brand_guardrails(
            content=gen["content"],
            channel=ch,
            subject=gen.get("subject", ""),
            sweetened_with=sweetened_with,
            pillar=req.pillar,
        )
        with get_conn() as conn:
            ch_cfg = conn.execute(
                "SELECT auto_approve_low_risk FROM channel_settings WHERE channel = ?", (ch,)
            ).fetchone()
            auto_ok = bool(ch_cfg and ch_cfg["auto_approve_low_risk"])
            if guard["passed"] and guard["risk_level"] == "LOW" and auto_ok:
                status = "APPROVED"
                auto_approved = 1
            else:
                status = "PENDING_APPROVAL"
                auto_approved = 0
            ts = now_ist_iso()
            cur = conn.execute(
                """
                INSERT INTO posts (
                    topic_id, pillar, channel, subject, content, status, risk_level,
                    auto_approved, guardrail_passed, guardrail_issues_json,
                    scheduled_for, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    req.topic_id,
                    req.pillar,
                    ch,
                    gen.get("subject", ""),
                    gen["content"],
                    status,
                    guard["risk_level"],
                    auto_approved,
                    1 if guard["passed"] else 0,
                    json.dumps(guard),
                    req.scheduled_for,
                    ts,
                    ts,
                ),
            )
            post_row = dict(conn.execute("SELECT * FROM posts WHERE id = ?", (cur.lastrowid,)).fetchone())
            post_row["provider"] = gen.get("provider", "unknown")
            created_posts.append(post_row)

    return {"created": created_posts}


@app.get("/api/posts")
def api_list_posts(status: Optional[str] = None, channel: Optional[str] = None) -> Dict[str, Any]:
    with get_conn() as conn:
        query = "SELECT * FROM posts WHERE 1=1"
        params: List[Any] = []
        if status:
            query += " AND status = ?"
            params.append(status)
        if channel:
            query += " AND channel = ?"
            params.append(channel)
        query += " ORDER BY scheduled_for ASC"
        rows = [dict(r) for r in conn.execute(query, params).fetchall()]
    return {"posts": rows}


@app.patch("/api/posts/{post_id}")
def api_update_post(post_id: int, req: PostUpdate) -> Dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Post not found")
        post = dict(row)
        if post["status"] == "PUBLISHED":
            raise HTTPException(status_code=400, detail="Cannot edit an already published post")
        new_subj = req.subject if req.subject is not None else post["subject"]
        new_content = req.content if req.content is not None else post["content"]
        new_sched = req.scheduled_for if req.scheduled_for is not None else post["scheduled_for"]
        guard = check_brand_guardrails(
            content=new_content,
            channel=post["channel"],
            subject=new_subj,
            pillar=post["pillar"],
        )
        conn.execute(
            """
            UPDATE posts
            SET subject = ?, content = ?, scheduled_for = ?,
                guardrail_passed = ?, guardrail_issues_json = ?,
                risk_level = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_subj,
                new_content,
                new_sched,
                1 if guard["passed"] else 0,
                json.dumps(guard),
                guard["risk_level"],
                now_ist_iso(),
                post_id,
            ),
        )
        return dict(conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone())


@app.post("/api/posts/{post_id}/approve")
def api_approve_post(post_id: int) -> Dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Post not found")
        post = dict(row)
        if post["status"] == "PUBLISHED":
            return post
        guard = check_brand_guardrails(
            content=post["content"],
            channel=post["channel"],
            subject=post["subject"],
            pillar=post["pillar"],
        )
        if not guard["passed"]:
            raise HTTPException(
                status_code=422,
                detail="Cannot approve post with brand_voice.md hard rule violations: " + "; ".join(guard["hard_violations"]),
            )
        conn.execute(
            "UPDATE posts SET status = 'APPROVED', retry_count = 0, next_retry_at = NULL, last_error = '', updated_at = ? WHERE id = ?",
            (now_ist_iso(), post_id),
        )
        return dict(conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone())


@app.post("/api/posts/{post_id}/retry")
def api_retry_post(post_id: int) -> Dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Post not found")
        if row["external_post_id"]:
            raise HTTPException(status_code=400, detail="Post already published; idempotency prevents re-publishing")
        conn.execute(
            "UPDATE posts SET status = 'APPROVED', retry_count = 0, next_retry_at = NULL, last_error = '', updated_at = ? WHERE id = ?",
            (now_ist_iso(), post_id),
        )
        return dict(conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone())


@app.post("/api/scheduler/tick")
async def api_scheduler_tick() -> Dict[str, int]:
    return await process_due_posts()


@app.patch("/api/channels/{channel}")
def api_update_channel(channel: str, req: ChannelSettingUpdate) -> Dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM channel_settings WHERE channel = ?", (channel,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Channel not found")
        en = int(req.enabled) if req.enabled is not None else row["enabled"]
        auto_a = int(req.auto_approve_low_risk) if req.auto_approve_low_risk is not None else row["auto_approve_low_risk"]
        sim = req.simulate_error if req.simulate_error is not None else row["simulate_error"]
        conn.execute(
            "UPDATE channel_settings SET enabled = ?, auto_approve_low_risk = ?, simulate_error = ? WHERE channel = ?",
            (en, auto_a, sim, channel),
        )
        return dict(conn.execute("SELECT * FROM channel_settings WHERE channel = ?", (channel,)).fetchone())


@app.get("/api/analytics")
def api_analytics() -> Dict[str, Any]:
    with get_conn() as conn:
        posts = [dict(r) for r in conn.execute("SELECT * FROM posts").fetchall()]
        logs = [dict(r) for r in conn.execute("SELECT * FROM publish_logs ORDER BY id DESC LIMIT 30").fetchall()]
        alerts = [dict(r) for r in conn.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT 20").fetchall()]
        pillars = [dict(r) for r in conn.execute("SELECT * FROM pillars").fetchall()]

    total_posts = len(posts)
    by_status: Dict[str, int] = {}
    by_pillar: Dict[str, int] = {}
    total_imp = total_likes = total_clicks = 0
    for p in posts:
        by_status[p["status"]] = by_status.get(p["status"], 0) + 1
        by_pillar[p["pillar"]] = by_pillar.get(p["pillar"], 0) + 1
        total_imp += p["impressions"]
        total_likes += p["likes"]
        total_clicks += p["clicks"]

    pillar_mix = []
    for pil in pillars:
        name = pil["pillar"]
        actual_cnt = by_pillar.get(name, 0)
        actual_pct = round((actual_cnt / total_posts) * 100, 1) if total_posts else 0.0
        pillar_mix.append({
            "pillar": name,
            "target_share": pil["share_of_posts"],
            "actual_count": actual_cnt,
            "actual_pct": actual_pct,
        })

    return {
        "total_posts": total_posts,
        "by_status": by_status,
        "total_impressions": total_imp,
        "total_likes": total_likes,
        "total_clicks": total_clicks,
        "pillar_mix": pillar_mix,
        "recent_logs": logs,
        "alerts": alerts,
    }


@app.post("/api/alerts/{alert_id}/resolve")
def api_resolve_alert(alert_id: int) -> Dict[str, str]:
    with get_conn() as conn:
        conn.execute("UPDATE alerts SET resolved = 1 WHERE id = ?", (alert_id,))
    return {"status": "resolved"}


@app.post("/api/copilot")
async def api_copilot(req: CopilotRequest) -> Dict[str, Any]:
    """Natural-language Marketing Copilot: infers channels, pillar, and product, then generates guarded drafts."""
    text = req.prompt.lower()
    channels = [c for c in ("telegram", "discord", "linkedin", "email", "instagram") if c in text]
    if not channels:
        channels = ["telegram", "discord"]

    pillar = "Snack moments"
    if any(w in text for w in ("launch", "offer", "cookie", "sankranti", "restock", "combo", "shipping")):
        pillar = "Offers and launches"
    elif any(w in text for w in ("founder", "story", "lesson", "dietitian", "startup", "retail")):
        pillar = "Founder journey"
    elif any(w in text for w in ("kitchen", "behind", "pack", "batch", "team")):
        pillar = "Behind the scenes"
    elif any(w in text for w in ("millet", "ragi", "jowar", "bajra", "label", "bake")):
        pillar = "Millet 101"

    product_sku = None
    with get_conn() as conn:
        for p in conn.execute("SELECT * FROM products").fetchall():
            if any(tok in text for tok in p["name"].lower().split()[:2]):
                product_sku = p["sku"]
                break

    from datetime import timedelta
    from backend.db import now_ist
    sched = req.scheduled_for or (now_ist() + timedelta(minutes=10)).isoformat(timespec="seconds")

    gen_req = GenerateRequest(
        topic=req.prompt.strip(),
        pillar=pillar,
        channels=channels,
        product_sku=product_sku,
        scheduled_for=sched,
    )
    res = await api_generate(gen_req)
    return {
        "inferred_pillar": pillar,
        "inferred_channels": channels,
        "inferred_product_sku": product_sku,
        **res,
    }


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
