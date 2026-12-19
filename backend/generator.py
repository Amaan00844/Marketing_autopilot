"""AI Content Generator for Millet Mama using Gemini or OpenAI HTTP APIs, with brand-voice fallback."""
import json
import os
from typing import Any, Dict, Optional

import httpx


BRAND_SYSTEM_PROMPT = """You are the marketing writer for Millet Mama, a 6-person Pune startup selling millet snacks (ragi, jowar, bajra, foxtail).
Brand Voice:
- Warm, a little cheeky, like a friend who knows food but never lectures.
- Simple English. Short sentences. One idea per post. Proud of Indian grains without being preachy.
- Hinglish is welcome ONLY on Instagram, Telegram, or WhatsApp ("snack-time ka scene sorted"). NEVER use Hinglish on LinkedIn or Email.
- Words we like: millet, crunchy, honest ingredients, tiffin-ready, desk snack, no maida, baked not fried (only for baked products), grandma-approved.
- NEVER use: "guilt-free", "superfood", "miracle", "detox", "clean eating", ALL CAPS shouting, >2 emojis, >5 hashtags, or competitor names.
- HARD RULES (NEVER VIOLATE):
  1. NO health or medical claims (never say cures, treats, prevents, or helps diabetes, PCOS, cholesterol, weight loss, etc.).
  2. Never say "sugar-free" for products with jaggery or cane sugar.
  3. Never use unapproved customer names/reviews.

Channel formats:
- instagram: visual-first, under 150 words, 3-5 hashtags, soft CTA.
- linkedin: founder Priya's first-person voice, a lesson or story, no hard selling, 120-200 words, no Hinglish.
- email: return JSON with "subject" (<50 chars) and "content" (one story, one product highlight, one quick tip, no Hinglish).
- telegram / discord: short, friendly, punchy (50-110 words), max 2 emojis, 2-3 hashtags.

Return ONLY valid JSON: {"subject": "...", "content": "..."} (leave subject empty "" unless channel is email)."""


def _extract_json_payload(raw_text: str) -> Dict[str, str]:
    text = raw_text.strip()
    if "<think>" in text and "</think>" in text:
        text = text.split("</think>", 1)[1].strip()
    if text.startswith("```"):
        parts = text.split("```")
        if len(parts) >= 2:
            text = parts[1]
            if text.startswith("json"):
                text = text[4:]
            text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            return {"subject": str(parsed.get("subject", "")), "content": str(parsed.get("content", "")).strip()}
        except Exception:
            pass
    return {"subject": "", "content": text}


async def generate_post_content(
    topic: str,
    pillar: str,
    channel: str,
    product: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    product_ctx = ""
    if product:
        product_ctx = (
            f"\nFeatured Product: {product['name']} (Rs {product['price_inr']}, {product['pack_size']}, "
            f"facts: {product['key_facts']}, sweetened_with: {product['sweetened_with']})."
        )
    user_prompt = (
        f"Topic: {topic}\nContent Pillar: {pillar}\nTarget Channel: {channel}{product_ctx}\n"
        f"Write one ready-to-publish post following all Millet Mama rules. Output JSON only."
    )

    nvidia_key = os.environ.get("NVIDIA_API_KEY", "").strip()
    nvidia_base = os.environ.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1").strip().rstrip("/")
    nvidia_model = os.environ.get("NVIDIA_LLM_MODEL", "qwen/qwen4-35b-a3b").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()

    if nvidia_key:
        candidates = [nvidia_model]
        if nvidia_model != "qwen/qwen4-35b-a3b":
            candidates.append("qwen/qwen4-35b-a3b")
        url = f"{nvidia_base}/chat/completions"
        async with httpx.AsyncClient(timeout=40.0, trust_env=False) as client:
            for model_id in candidates:
                try:
                    payload = {
                        "model": model_id,
                        "messages": [
                            {"role": "system", "content": BRAND_SYSTEM_PROMPT},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0.7,
                        "max_tokens": 1200,
                        "chat_template_kwargs": {"thinking": False},
                    }
                    r = await client.post(url, headers={"Authorization": f"Bearer {nvidia_key}"}, json=payload)
                    if r.status_code == 200:
                        msg = r.json()["choices"][0]["message"]
                        raw_text = (msg.get("content") or "").strip()
                        if raw_text:
                            parsed = _extract_json_payload(raw_text)
                            if parsed["content"]:
                                return {
                                    "subject": parsed["subject"],
                                    "content": parsed["content"],
                                    "provider": f"nvidia/{model_id}",
                                }
                except Exception:
                    continue

    if gemini_key:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}"
            payload = {
                "system_instruction": {"parts": [{"text": BRAND_SYSTEM_PROMPT}]},
                "contents": [{"parts": [{"text": user_prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.7},
            }
            async with httpx.AsyncClient(timeout=25.0) as client:
                r = await client.post(url, json=payload)
                if r.status_code == 200:
                    data = r.json()
                    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
                    parsed = json.loads(raw_text)
                    return {
                        "subject": parsed.get("subject", ""),
                        "content": parsed.get("content", "").strip(),
                        "provider": "gemini-2.5-flash",
                    }
        except Exception:
            pass

    if openai_key:
        try:
            url = "https://api.openai.com/v1/chat/completions"
            payload = {
                "model": "gpt-4o-mini",
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": BRAND_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.7,
            }
            async with httpx.AsyncClient(timeout=25.0) as client:
                r = await client.post(url, headers={"Authorization": f"Bearer {openai_key}"}, json=payload)
                if r.status_code == 200:
                    raw_text = r.json()["choices"][0]["message"]["content"]
                    parsed = json.loads(raw_text)
                    return {
                        "subject": parsed.get("subject", ""),
                        "content": parsed.get("content", "").strip(),
                        "provider": "openai-gpt-4o-mini",
                    }
        except Exception:
            pass

    return _fallback_template(topic, pillar, channel, product)


def _fallback_template(
    topic: str,
    pillar: str,
    channel: str,
    product: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    prod_name = product["name"] if product else "Ragi Chips Classic Salted"
    prod_facts = product["key_facts"] if product else "baked not fried, no maida, honest ingredients"
    prod_price = f"Rs {int(product['price_inr'])}" if product else "Rs 99"

    if channel == "linkedin":
        content = (
            f"When we started Millet Mama in Pune, people asked us why anyone would switch from regular snacks to {topic.lower()}.\n\n"
            f"As a former dietitian, I saw the same thing every week: folks wanted something crunchy for their 4pm desk break or their kids' tiffin, "
            f"without reading a label full of fillers. That is why we built {prod_name} around honest ingredients ({prod_facts}).\n\n"
            f"Running a 6-person food startup means we test every batch in our own kitchen before it ever reaches a box. "
            f"No shortcuts, no loud claims—just grandma-approved Indian grains made for modern schedules.\n\n"
            f"What is one snack swap that actually stuck for your team?"
        )
        return {"subject": "", "content": content, "provider": "brand-template-fallback"}

    if channel == "email":
        subj = f"{topic[:38]} | Millet Mama"[:48]
        content = (
            f"Hi friend,\n\n"
            f"This week from our Pune kitchen: {topic}.\n\n"
            f"Product spotlight: {prod_name} ({prod_price}) — {prod_facts}. It is tiffin-ready, crunchy, and made with honest ingredients.\n\n"
            f"Quick tip: keep a pack at your desk with evening chai so the 4pm snack-time crunch is always sorted.\n\n"
            f"Warmly,\nPriya & the Millet Mama team"
        )
        return {"subject": subj, "content": content, "provider": "brand-template-fallback"}

    if channel == "instagram":
        content = (
            f"{topic} — snack-time ka scene sorted!\n\n"
            f"Meet {prod_name} ({prod_price}): {prod_facts}, grandma-approved crunch, and zero maida. "
            f"Perfect for your 4pm desk snack or the kids' tiffin box.\n\n"
            f"Which flavour are you grabbing first? Tell us below!\n\n"
            f"#MilletMama #HonestIngredients #TiffinReady #IndianGrains"
        )
        return {"subject": "", "content": content, "provider": "brand-template-fallback"}

    # telegram / discord
    content = (
        f"{topic}\n\n"
        f"Snack-time ka scene sorted with {prod_name} ({prod_price}) — {prod_facts}, crunchy, and tiffin-ready. "
        f"Honest ingredients from our Pune kitchen.\n\n"
        f"#MilletMama #DeskSnack #HonestIngredients"
    )
    return {"subject": "", "content": content, "provider": "brand-template-fallback"}
