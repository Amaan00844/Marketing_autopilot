"""SQLite persistence layer for Millet Mama Marketing Autopilot."""
import csv
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "01-marketing-autopilot" / "data"
if not DATA_DIR.exists():
    DATA_DIR = BASE_DIR / "data"

IST = timezone(timedelta(hours=5, minutes=30))


def get_db_path() -> Path:
    return Path(os.environ.get("DB_PATH", str(BASE_DIR / "autopilot.db")))


def now_ist() -> datetime:
    return datetime.now(IST)


def now_ist_iso() -> str:
    return now_ist().isoformat(timespec="seconds")


@contextmanager
def get_conn():
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS pillars (
                pillar TEXT PRIMARY KEY,
                description TEXT NOT NULL,
                share_of_posts TEXT NOT NULL,
                best_channels TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS products (
                sku TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                price_inr REAL NOT NULL,
                pack_size TEXT NOT NULL,
                key_facts TEXT NOT NULL,
                sweetened_with TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS topics (
                topic_id TEXT PRIMARY KEY,
                pillar TEXT NOT NULL,
                topic TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'BACKLOG',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS channel_settings (
                channel TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                auto_approve_low_risk INTEGER NOT NULL DEFAULT 1,
                simulate_error TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                topic_id TEXT,
                pillar TEXT NOT NULL,
                channel TEXT NOT NULL,
                subject TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
                risk_level TEXT NOT NULL DEFAULT 'LOW',
                auto_approved INTEGER NOT NULL DEFAULT 0,
                guardrail_passed INTEGER NOT NULL DEFAULT 1,
                guardrail_issues_json TEXT NOT NULL DEFAULT '[]',
                scheduled_for TEXT NOT NULL,
                published_at TEXT,
                external_post_id TEXT,
                external_url TEXT,
                publish_lock_id TEXT,
                retry_count INTEGER NOT NULL DEFAULT 0,
                next_retry_at TEXT,
                last_error TEXT DEFAULT '',
                impressions INTEGER NOT NULL DEFAULT 0,
                likes INTEGER NOT NULL DEFAULT 0,
                clicks INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS publish_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id INTEGER NOT NULL,
                channel TEXT NOT NULL,
                attempt INTEGER NOT NULL,
                status TEXT NOT NULL,
                http_status INTEGER,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (post_id) REFERENCES posts(id)
            );

            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                severity TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                post_id INTEGER,
                resolved INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            """
        )

    seed_initial_data()


def seed_initial_data() -> None:
    with get_conn() as conn:
        # Seed channels
        channels = [
            ("telegram", "Telegram Channel", 1, 1, ""),
            ("discord", "Discord Community", 1, 1, ""),
            ("email", "Email Newsletter (Resend)", 1, 0, ""),
            ("linkedin", "LinkedIn Founder Page", 1, 0, ""),
            ("instagram", "Instagram (Draft / Graph API)", 1, 0, ""),
        ]
        for ch, name, en, auto_app, sim in channels:
            conn.execute(
                """
                INSERT OR IGNORE INTO channel_settings (channel, display_name, enabled, auto_approve_low_risk, simulate_error)
                VALUES (?, ?, ?, ?, ?)
                """,
                (ch, name, en, auto_app, sim),
            )

        if DATA_DIR.exists():
            if conn.execute("SELECT COUNT(*) FROM pillars").fetchone()[0] == 0:
                with open(DATA_DIR / "content_pillars.csv", encoding="utf-8") as f:
                    for r in csv.DictReader(f):
                        conn.execute(
                            "INSERT OR IGNORE INTO pillars (pillar, description, share_of_posts, best_channels) VALUES (?, ?, ?, ?)",
                            (r["pillar"], r["description"], r["share_of_posts"], r["best_channels"]),
                        )
            if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
                with open(DATA_DIR / "products.csv", encoding="utf-8") as f:
                    for r in csv.DictReader(f):
                        conn.execute(
                            "INSERT OR IGNORE INTO products (sku, name, price_inr, pack_size, key_facts, sweetened_with) VALUES (?, ?, ?, ?, ?, ?)",
                            (r["sku"], r["name"], float(r["price_inr"]), r["pack_size"], r["key_facts"], r["sweetened_with"]),
                        )
            if conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0] == 0:
                ts = now_ist_iso()
                with open(DATA_DIR / "topics.csv", encoding="utf-8") as f:
                    for r in csv.DictReader(f):
                        conn.execute(
                            "INSERT OR IGNORE INTO topics (topic_id, pillar, topic, status, created_at) VALUES (?, ?, ?, 'BACKLOG', ?)",
                            (r["topic_id"], r["pillar"], r["topic"], ts),
                        )

        # Seed a few sample published + scheduled posts if posts table is empty so the founder immediately sees a live month view
        if conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 0:
            now = now_ist()
            samples = [
                ("T01", "Millet 101", "telegram", "",
                 "Ever wondered why our grandmothers swore by ragi and jowar? Millet grains need way less water and pack honest crunch without maida. Snack-time ka scene sorted! #MilletMama #HonestIngredients #Ragi",
                 "PUBLISHED", "LOW", 1, (now - timedelta(days=3)).isoformat(timespec="seconds"), (now - timedelta(days=3)).isoformat(timespec="seconds"), "tg_seed_101", 420, 38, 19),
                ("T18", "Founder journey", "linkedin", "",
                 "I left my dietitian job to build Millet Mama because I was tired of reading snack labels that needed a chemistry degree.\n\nOur rule in the Pune kitchen is simple: honest ingredients, baked not fried where we can, and zero fake promises.\n\nRunning a 6-person team means we still pack orders ourselves on busy days—and every repeat customer keeps us going.",
                 "PUBLISHED", "HIGH", 0, (now - timedelta(days=2)).isoformat(timespec="seconds"), (now - timedelta(days=2)).isoformat(timespec="seconds"), "li_seed_102", 890, 64, 31),
                ("T07", "Snack moments", "discord", "",
                 "The 4pm desk slump is real. Keep a pack of Ragi Chips Classic Salted (baked, not fried, 5g protein) in your drawer so you don't reach for random fried junk. #DeskSnack #MilletMama #TiffinReady",
                 "PUBLISHED", "LOW", 1, (now - timedelta(days=1)).isoformat(timespec="seconds"), (now - timedelta(days=1)).isoformat(timespec="seconds"), "dc_seed_103", 315, 29, 14),
                ("T24", "Offers and launches", "email", "Ragi Choco Cookies launch 15 Jan",
                 "Hi there,\n\nBig news from our Pune kitchen: Ragi Choco Cookies launch on 15 January! Made with ragi flour, dark chocolate, and cane sugar—no maida, grandma-approved crunch.\n\nQuick tip: pair two cookies with warm milk for an easy evening tiffin.",
                 "PENDING_APPROVAL", "HIGH", 0, (now + timedelta(days=2)).isoformat(timespec="seconds"), None, None, 0, 0, 0),
            ]
            for tid, pil, ch, subj, cont, st, risk, auto_a, sched, pub_at, ext_id, imp, likes, clicks in samples:
                conn.execute(
                    """
                    INSERT INTO posts (
                        topic_id, pillar, channel, subject, content, status, risk_level,
                        auto_approved, guardrail_passed, guardrail_issues_json,
                        scheduled_for, published_at, external_post_id,
                        impressions, likes, clicks, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, '[]', ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (tid, pil, ch, subj, cont, st, risk, auto_a, sched, pub_at, ext_id, imp, likes, clicks, now_ist_iso(), now_ist_iso()),
                )
