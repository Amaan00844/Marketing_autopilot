"""Automated tests for Millet Mama Marketing Autopilot."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.db import now_ist
from backend.guardrails import check_brand_guardrails
from backend.main import app


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test_autopilot.db"))
    monkeypatch.setattr("backend.main._load_dotenv", lambda: None)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_brand_guardrails_hard_rules():
    # Medical claim blocked
    res1 = check_brand_guardrails("Our ragi chips cure diabetes and help weight loss.", "telegram")
    assert res1["passed"] is False
    assert len(res1["hard_violations"]) >= 2

    # Sugar-free on jaggery cookies blocked
    res2 = check_brand_guardrails("Try our sugar-free Bajra Jaggery Cookies!", "instagram", sweetened_with="jaggery")
    assert res2["passed"] is False

    # Banned buzzword blocked
    res3 = check_brand_guardrails("Guilt-free superfood snack for your desk!", "telegram")
    assert res3["passed"] is False

    # Clean on-brand post passes
    res4 = check_brand_guardrails(
        "Snack-time ka scene sorted with Ragi Chips. Baked not fried, honest ingredients. #MilletMama #DeskSnack",
        "telegram",
        pillar="Snack moments",
    )
    assert res4["passed"] is True
    assert res4["risk_level"] == "LOW"


def test_generate_schedule_idempotent_publish_and_failures():
    with TestClient(app) as client:
        boot = client.get("/api/bootstrap").json()
        assert len(boot["topics"]) == 30
        assert len(boot["products"]) == 8
        assert len(boot["pillars"]) == 5

        # Add a custom topic
        t = client.post("/api/topics", json={"pillar": "Snack moments", "topic": "Evening chai with ragi chips"}).json()
        assert t["topic_id"].startswith("T")

        # Generate for telegram + discord due 1 minute ago (should auto-approve low-risk)
        due_time = (now_ist() - timedelta(minutes=1)).isoformat(timespec="seconds")
        gen = client.post(
            "/api/generate",
            json={
                "topic_id": t["topic_id"],
                "topic": t["topic"],
                "pillar": "Snack moments",
                "channels": ["telegram", "discord"],
                "product_sku": "MM-RCH-01",
                "scheduled_for": due_time,
            },
        ).json()
        assert len(gen["created"]) == 2
        assert all(p["status"] == "APPROVED" for p in gen["created"])

        # Mock official API publish and run scheduler twice -> must publish once and NEVER twice!
        mock_pub = AsyncMock(return_value={"external_post_id": "tg_999", "external_url": "", "http_status": 200, "raw_response": "ok"})
        with patch("backend.scheduler.publish_to_channel", mock_pub):
            tick1 = client.post("/api/scheduler/tick").json()
            tick2 = client.post("/api/scheduler/tick").json()
            assert tick1["published"] + tick2["published"] <= 2
            posts = client.get("/api/posts").json()["posts"]
            tg_dc = [p for p in posts if p["topic_id"] == t["topic_id"]]
            assert len(tg_dc) == 2
            assert all(p["status"] == "PUBLISHED" for p in tg_dc)
            assert mock_pub.call_count <= 2

        # Test 401 simulated token expiry creates FAILED post + CRITICAL alert
        client.patch("/api/channels/telegram", json={"simulate_error": "401_TOKEN_EXPIRED"})
        gen2 = client.post(
            "/api/generate",
            json={
                "topic": "Ragi puff break",
                "pillar": "Snack moments",
                "channels": ["telegram"],
                "scheduled_for": due_time,
            },
        ).json()
        tick3 = client.post("/api/scheduler/tick").json()
        assert tick3["failed"] == 1
        an = client.get("/api/analytics").json()
        assert any("401" in a["message"] for a in an["alerts"])


def test_copilot_endpoint():
    with TestClient(app) as client:
        res = client.post(
            "/api/copilot",
            json={"prompt": "Write a LinkedIn founder story about leaving my dietitian job"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["inferred_pillar"] == "Founder journey"
        assert data["inferred_channels"] == ["linkedin"]
        assert len(data["created"]) == 1
        assert data["created"][0]["guardrail_passed"] == 1
