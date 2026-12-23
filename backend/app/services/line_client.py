"""Small LINE Messaging API client used by workers and reply handlers."""
import httpx

from app.core.config import settings

API_ROOT = "https://api.line.me/v2/bot"
CONTENT_ROOT = "https://api-data.line.me/v2/bot/message"


def _headers() -> dict[str, str]:
    if not settings.LINE_CHANNEL_ACCESS_TOKEN:
        raise RuntimeError("LINE_CHANNEL_ACCESS_TOKEN is not configured")
    return {"Authorization": f"Bearer {settings.LINE_CHANNEL_ACCESS_TOKEN}"}


def reply_message(reply_token: str, text: str) -> None:
    response = httpx.post(
        f"{API_ROOT}/message/reply",
        headers={**_headers(), "Content-Type": "application/json"},
        json={"replyToken": reply_token, "messages": [{"type": "text", "text": text[:5000]}]},
        timeout=10,
    )
    response.raise_for_status()


def push_message(user_or_group_id: str, text: str) -> None:
    response = httpx.post(
        f"{API_ROOT}/message/push",
        headers={**_headers(), "Content-Type": "application/json"},
        json={"to": user_or_group_id, "messages": [{"type": "text", "text": text[:5000]}]},
        timeout=10,
    )
    response.raise_for_status()


def download_content(message_id: str) -> tuple[bytes, str | None]:
    response = httpx.get(f"{CONTENT_ROOT}/{message_id}/content", headers=_headers(), timeout=30)
    response.raise_for_status()
    return response.content, response.headers.get("content-type")


def quota_used() -> int:
    response = httpx.get(f"{API_ROOT}/message/quota/consumption", headers=_headers(), timeout=10)
    response.raise_for_status()
    return response.json()["totalUsage"]
