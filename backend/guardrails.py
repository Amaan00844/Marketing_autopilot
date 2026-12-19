"""Deterministic Brand Voice & Hard-Rules Guardrail Engine for Millet Mama."""
import re
from typing import Any, Dict, List

MEDICAL_CLAIM_PATTERNS = [
    r"\bcure[sd]?\b",
    r"\btreat[s]?\b",
    r"\bprevent[s]?\b",
    r"\bdiabet(es|ic)\b",
    r"\bpcos\b",
    r"\bpcod\b",
    r"\bcholesterol\b",
    r"\bweight\s*loss\b",
    r"\blose\s*weight\b",
    r"\bfat\s*burn\b",
    r"\bslim(ming)?\b",
    r"\bblood\s*sugar\b",
    r"\bhypertension\b",
    r"\bthyroid\b",
    r"\bmedic(ine|al)\b",
]

AVOID_WORDS = [
    "guilt-free",
    "guilt free",
    "superfood",
    "miracle",
    "detox",
    "clean eating",
]

HINGLISH_MARKERS = [
    "ka scene",
    "sorted",
    "mast",
    "yaar",
    "chai",
    "nashta",
    "desi",
    "ghar",
]

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F9FF"
    "\U00002600-\U000027BF"
    "\U0001FA00-\U0001FAFF"
    "]",
    flags=re.UNICODE,
)


def check_brand_guardrails(
    content: str,
    channel: str,
    subject: str = "",
    sweetened_with: str = "",
    pillar: str = "",
) -> Dict[str, Any]:
    """Evaluate content against all Millet Mama brand_voice.md hard and style rules."""
    hard_violations: List[str] = []
    warnings: List[str] = []
    text = f"{subject}\n{content}".strip()
    lower = text.lower()

    # 1. Hard Rule: No health or medical claims
    for pat in MEDICAL_CLAIM_PATTERNS:
        m = re.search(pat, lower)
        if m:
            hard_violations.append(
                f"Medical/health or weight-loss claim detected ('{m.group(0)}') — strictly forbidden by brand_voice.md."
            )

    # 2. Hard Rule: Never say "sugar-free" for products with jaggery or any sweetener
    has_sweetener = sweetened_with.lower() in ("jaggery", "cane sugar") or any(
        w in lower for w in ("jaggery", "cookies", "choco", "sankranti", "cane sugar", "sweetener")
    )
    if has_sweetener and re.search(r"\bsugar[\s-]?free\b|\bno\s+sugar\b", lower):
        hard_violations.append(
            "Cannot claim 'sugar-free' or 'no sugar' when product/post involves jaggery or cane sugar."
        )

    # 3. Style Rule: Avoid banned buzzwords
    for w in AVOID_WORDS:
        if w in lower:
            hard_violations.append(f"Uses banned brand buzzword '{w}'.")

    # 4. Style Rule: Max 2 emojis
    emojis = EMOJI_RE.findall(text)
    if len(emojis) > 2:
        warnings.append(f"Found {len(emojis)} emojis (limit is 2 per post).")

    # 5. Style Rule: Max 5 hashtags
    hashtags = re.findall(r"#\w+", content)
    if len(hashtags) > 5:
        warnings.append(f"Found {len(hashtags)} hashtags (limit is 5).")

    # 6. Style Rule: No ALL CAPS shouting (words >= 4 letters, excluding common acronyms)
    allowed_caps = {"INDIA", "PUNE", "MUMBAI", "RAGI", "BAJRA", "JOWAR", "CHAI"}
    caps_words = [
        w for w in re.findall(r"\b[A-Z]{4,}\b", content) if w not in allowed_caps
    ]
    if caps_words:
        warnings.append(f"Avoid ALL CAPS shouting: {', '.join(caps_words[:3])}.")

    # 7. Channel-specific checks
    word_count = len(content.split())
    if channel == "instagram":
        if word_count > 150:
            warnings.append(f"Instagram caption is {word_count} words (must be under 150).")
        if len(hashtags) < 3 or len(hashtags) > 5:
            warnings.append(f"Instagram recommends 3–5 hashtags (found {len(hashtags)}).")
    elif channel == "linkedin":
        if word_count < 80 or word_count > 260:
            warnings.append(f"LinkedIn post is {word_count} words (target 120–250 words).")
        for hm in ("ka scene", "yaar"):
            if hm in lower:
                warnings.append(f"Hinglish phrase '{hm}' is not allowed on LinkedIn.")
    elif channel == "email":
        if not subject.strip():
            hard_violations.append("Email newsletter requires a subject line.")
        elif len(subject.strip()) >= 50:
            warnings.append(f"Email subject is {len(subject.strip())} chars (must be under 50).")
        for hm in ("ka scene", "yaar"):
            if hm in lower:
                warnings.append(f"Hinglish phrase '{hm}' is not allowed in Email newsletters.")

    # Risk classification: High risk for Offers/Launches, Founder journey, or any warnings
    risk_level = "HIGH" if (pillar in ("Offers and launches", "Founder journey") or hard_violations or warnings) else "LOW"

    return {
        "passed": len(hard_violations) == 0,
        "hard_violations": hard_violations,
        "warnings": warnings,
        "risk_level": risk_level,
        "word_count": word_count,
        "emoji_count": len(emojis),
        "hashtag_count": len(hashtags),
    }
