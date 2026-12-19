"""Official HTTP API publishers for Telegram, Discord, Email (Resend), LinkedIn, and Instagram."""
import os
from typing import Any, Dict

import httpx


class PublishError(Exception):
    def __init__(self, message: str, http_status: int = 500, retryable: bool = True):
        super().__init__(message)
        self.http_status = http_status
        self.retryable = retryable


async def publish_to_channel(
    channel: str,
    content: str,
    subject: str = "",
    simulate_error: str = "",
) -> Dict[str, Any]:
    """Publish content to the target channel's official API.

    Supports `simulate_error` ('401_TOKEN_EXPIRED' or '503_PLATFORM_ERROR') for
    deterministic failure & retry testing without breaking live credentials.
    """
    if simulate_error == "401_TOKEN_EXPIRED":
        raise PublishError(
            f"{channel} API returned 401 Unauthorized: access token expired or revoked.",
            http_status=401,
            retryable=False,
        )
    if simulate_error == "503_PLATFORM_ERROR":
        raise PublishError(
            f"{channel} API returned 503 Service Unavailable: upstream timeout.",
            http_status=503,
            retryable=True,
        )

    if channel == "telegram":
        return await _publish_telegram(content)
    if channel == "discord":
        return await _publish_discord(content)
    if channel == "email":
        return await _publish_email(subject, content)
    if channel == "linkedin":
        return await _publish_linkedin(content)
    if channel == "instagram":
        raise PublishError(
            "Instagram Graph API requires a public image_url + Meta Business approval; connect IG_ACCESS_TOKEN to enable.",
            http_status=400,
            retryable=False,
        )
    raise PublishError(f"Unsupported channel: {channel}", http_status=400, retryable=False)


async def _publish_telegram(content: str) -> Dict[str, Any]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise PublishError(
            "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID in environment variables.",
            http_status=401,
            retryable=False,
        )
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
        r = await client.post(url, json={"chat_id": chat_id, "text": content})
        if r.status_code in (401, 403):
            raise PublishError(f"Telegram auth failed ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=False)
        if r.status_code >= 500 or r.status_code == 429:
            raise PublishError(f"Telegram transient error ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=True)
        if r.status_code != 200:
            raise PublishError(f"Telegram error ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=False)
        data = r.json()
        msg_id = str(data["result"]["message_id"])
        return {
            "external_post_id": f"tg_{msg_id}",
            "external_url": "",
            "http_status": 200,
            "raw_response": f"Telegram message_id={msg_id}",
        }


async def _publish_discord(content: str) -> Dict[str, Any]:
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url:
        raise PublishError(
            "Missing DISCORD_WEBHOOK_URL in environment variables.",
            http_status=401,
            retryable=False,
        )
    sep = "&" if "?" in webhook_url else "?"
    url = f"{webhook_url}{sep}wait=true"
    async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
        r = await client.post(url, json={"content": content[:2000], "username": "Millet Mama Autopilot"})
        if r.status_code in (401, 403, 404):
            raise PublishError(f"Discord webhook invalid/revoked ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=False)
        if r.status_code >= 500 or r.status_code == 429:
            raise PublishError(f"Discord transient error ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=True)
        if r.status_code not in (200, 204):
            raise PublishError(f"Discord error ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=False)
        data = r.json() if r.text else {}
        msg_id = str(data.get("id", "dc_ok"))
        return {
            "external_post_id": f"dc_{msg_id}",
            "external_url": "",
            "http_status": r.status_code,
            "raw_response": f"Discord message_id={msg_id}",
        }


async def _publish_email(subject: str, content: str) -> Dict[str, Any]:
    api_key = os.environ.get("RESEND_API_KEY", "").strip()
    from_email = os.environ.get("RESEND_FROM_EMAIL", "onboarding@resend.dev").strip()
    to_email = os.environ.get("EMAIL_TEST_RECIPIENT", "").strip()
    if not api_key or not to_email:
        raise PublishError(
            "Missing RESEND_API_KEY or EMAIL_TEST_RECIPIENT in environment variables.",
            http_status=401,
            retryable=False,
        )
    html_body = "<p>" + content.replace("\n\n", "</p><p>").replace("\n", "<br/>") + "</p>"
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"from": from_email, "to": [to_email], "subject": subject, "html": html_body},
        )
        if r.status_code in (401, 403):
            raise PublishError(f"Resend auth failed ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=False)
        if r.status_code >= 500 or r.status_code == 429:
            raise PublishError(f"Resend transient error ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=True)
        if r.status_code not in (200, 201):
            raise PublishError(f"Resend error ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=False)
        eid = str(r.json().get("id", "email_ok"))
        return {
            "external_post_id": f"email_{eid}",
            "external_url": "",
            "http_status": r.status_code,
            "raw_response": f"Resend id={eid}",
        }


async def _publish_linkedin(content: str) -> Dict[str, Any]:
    token = os.environ.get("LINKEDIN_ACCESS_TOKEN", "").strip()
    author = os.environ.get("LINKEDIN_AUTHOR_URN", "").strip()
    if not token or not author:
        raise PublishError(
            "Missing LINKEDIN_ACCESS_TOKEN or LINKEDIN_AUTHOR_URN in environment variables.",
            http_status=401,
            retryable=False,
        )
    payload = {
        "author": author,
        "commentary": content,
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(
            "https://api.linkedin.com/rest/posts",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Restli-Protocol-Version": "2.0.0",
                "LinkedIn-Version": "202405",
            },
            json=payload,
        )
        if r.status_code in (401, 403):
            raise PublishError(f"LinkedIn auth failed ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=False)
        if r.status_code >= 500 or r.status_code == 429:
            raise PublishError(f"LinkedIn transient error ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=True)
        if r.status_code not in (200, 201):
            raise PublishError(f"LinkedIn error ({r.status_code}): {r.text[:200]}", http_status=r.status_code, retryable=False)
        post_urn = r.headers.get("x-restli-id", "li_ok")
        return {
            "external_post_id": post_urn,
            "external_url": f"https://www.linkedin.com/feed/update/{post_urn}/",
            "http_status": r.status_code,
            "raw_response": f"LinkedIn urn={post_urn}",
        }
