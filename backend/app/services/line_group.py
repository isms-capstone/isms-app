"""Pure LINE group command parsing and context helpers."""
from datetime import datetime, timedelta


def is_case_command(text: str | None) -> bool:
    if not text:
        return False
    value = text.strip().lower()
    return value.startswith("#เคส") or value.startswith("#case")


def is_bot_mention(event: dict) -> bool:
    message = event.get("message") or {}
    text = message.get("text") or ""
    mention = message.get("mention", {}).get("mentionees", [])
    return bool(mention) or text.strip().lower().startswith(("@isms", "@bot"))


def should_create_case(event: dict) -> bool:
    message = event.get("message") or {}
    text = message.get("text")
    return is_case_command(text) or is_bot_mention(event)


def context_since(now: datetime, minutes: int = 10) -> datetime:
    return now - timedelta(minutes=minutes)
