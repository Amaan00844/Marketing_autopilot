"""Idempotent background scheduler with exponential backoff retries and failure alerting."""
import asyncio
import json
import uuid
from datetime import timedelta
from typing import Any, Dict, List

from backend.db import get_conn, now_ist, now_ist_iso
from backend.guardrails import check_brand_guardrails
from backend.publishers import PublishError, publish_to_channel

BACKOFF_SECONDS = [30, 120, 300]
MAX_RETRIES = 3


async def process_due_posts() -> Dict[str, int]:
    """Claim and publish all due APPROVED posts (and retryable FAILED/RETRY_WAIT posts)."""
    now = now_ist()
    now_iso = now.isoformat(timespec="seconds")
    stats = {"claimed": 0, "published": 0, "retried": 0, "failed": 0}

    with get_conn() as conn:
        due_rows = conn.execute(
            """
            SELECT id FROM posts
            WHERE external_post_id IS NULL
              AND (
                (status = 'APPROVED' AND scheduled_for <= ?)
                OR (status = 'RETRY_WAIT' AND next_retry_at IS NOT NULL AND next_retry_at <= ?)
              )
            ORDER BY scheduled_for ASC
            """,
            (now_iso, now_iso),
        ).fetchall()

    for row in due_rows:
        post_id = row["id"]
        lock_id = str(uuid.uuid4())
        with get_conn() as conn:
            # Atomic idempotency claim: only 1 worker can transition APPROVED/RETRY_WAIT -> PUBLISHING
            cur = conn.execute(
                """
                UPDATE posts
                SET status = 'PUBLISHING', publish_lock_id = ?, updated_at = ?
                WHERE id = ?
                  AND external_post_id IS NULL
                  AND status IN ('APPROVED', 'RETRY_WAIT')
                """,
                (lock_id, now_ist_iso(), post_id),
            )
            if cur.rowcount == 0:
                continue
            post = dict(conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone())
            ch_cfg = conn.execute(
                "SELECT * FROM channel_settings WHERE channel = ?", (post["channel"],)
            ).fetchone()
            simulate_error = ch_cfg["simulate_error"] if ch_cfg else ""

        stats["claimed"] += 1

        # Final safety check: never publish anything that violates brand_voice.md hard rules!
        guard = check_brand_guardrails(
            content=post["content"],
            channel=post["channel"],
            subject=post["subject"],
            pillar=post["pillar"],
        )
        if not guard["passed"]:
            err_msg = "Blocked by brand_voice.md hard rule: " + "; ".join(guard["hard_violations"])
            with get_conn() as conn:
                conn.execute(
                    """
                    UPDATE posts
                    SET status = 'FAILED', last_error = ?, guardrail_passed = 0,
                        guardrail_issues_json = ?, publish_lock_id = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (err_msg, json.dumps(guard), now_ist_iso(), post_id),
                )
                conn.execute(
                    """
                    INSERT INTO publish_logs (post_id, channel, attempt, status, http_status, message, created_at)
                    VALUES (?, ?, ?, 'BLOCKED_GUARDRAIL', 422, ?, ?)
                    """,
                    (post_id, post["channel"], post["retry_count"] + 1, err_msg, now_ist_iso()),
                )
                conn.execute(
                    """
                    INSERT INTO alerts (severity, title, message, post_id, created_at)
                    VALUES ('CRITICAL', ?, ?, ?, ?)
                    """,
                    (f"Guardrail blocked post #{post_id} ({post['channel']})", err_msg, post_id, now_ist_iso()),
                )
            stats["failed"] += 1
            continue

        attempt = post["retry_count"] + 1
        try:
            result = await publish_to_channel(
                channel=post["channel"],
                content=post["content"],
                subject=post["subject"],
                simulate_error=simulate_error,
            )
            pub_ts = now_ist_iso()
            with get_conn() as conn:
                conn.execute(
                    """
                    UPDATE posts
                    SET status = 'PUBLISHED', published_at = ?, external_post_id = ?,
                        external_url = ?, last_error = '', publish_lock_id = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (pub_ts, result["external_post_id"], result.get("external_url", ""), pub_ts, post_id),
                )
                conn.execute(
                    """
                    INSERT INTO publish_logs (post_id, channel, attempt, status, http_status, message, created_at)
                    VALUES (?, ?, ?, 'SUCCESS', ?, ?, ?)
                    """,
                    (post_id, post["channel"], attempt, result["http_status"], result["raw_response"], pub_ts),
                )
            stats["published"] += 1

        except PublishError as exc:
            err_ts = now_ist_iso()
            if exc.retryable and attempt < MAX_RETRIES:
                delay = BACKOFF_SECONDS[min(attempt - 1, len(BACKOFF_SECONDS) - 1)]
                next_try = (now_ist() + timedelta(seconds=delay)).isoformat(timespec="seconds")
                with get_conn() as conn:
                    conn.execute(
                        """
                        UPDATE posts
                        SET status = 'RETRY_WAIT', retry_count = ?, next_retry_at = ?,
                            last_error = ?, publish_lock_id = NULL, updated_at = ?
                        WHERE id = ?
                        """,
                        (attempt, next_try, str(exc), err_ts, post_id),
                    )
                    conn.execute(
                        """
                        INSERT INTO publish_logs (post_id, channel, attempt, status, http_status, message, created_at)
                        VALUES (?, ?, ?, 'RETRY_SCHEDULED', ?, ?, ?)
                        """,
                        (post_id, post["channel"], attempt, exc.http_status, f"{exc} (retry in {delay}s)", err_ts),
                    )
                stats["retried"] += 1
            else:
                with get_conn() as conn:
                    conn.execute(
                        """
                        UPDATE posts
                        SET status = 'FAILED', retry_count = ?, last_error = ?,
                            publish_lock_id = NULL, updated_at = ?
                        WHERE id = ?
                        """,
                        (attempt, str(exc), err_ts, post_id),
                    )
                    conn.execute(
                        """
                        INSERT INTO publish_logs (post_id, channel, attempt, status, http_status, message, created_at)
                        VALUES (?, ?, ?, 'FAILED', ?, ?, ?)
                        """,
                        (post_id, post["channel"], attempt, exc.http_status, str(exc), err_ts),
                    )
                    conn.execute(
                        """
                        INSERT INTO alerts (severity, title, message, post_id, created_at)
                        VALUES ('CRITICAL', ?, ?, ?, ?)
                        """,
                        (
                            f"Publish failed on {post['channel']} (Post #{post_id})",
                            str(exc),
                            post_id,
                            err_ts,
                        ),
                    )
                stats["failed"] += 1

    return stats


async def scheduler_loop(stop_event: asyncio.Event, interval_seconds: int = 10) -> None:
    while not stop_event.is_set():
        try:
            await process_due_posts()
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue
