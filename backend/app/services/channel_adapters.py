"""Channel adapter boundary used by the durable message worker.

Register another implementation here to add a transport without embedding its
HTTP details in the ticket intake or queue-processing code.
"""
from typing import Protocol

from app.services import line_client


class ChannelAdapterNotFound(RuntimeError):
    pass


class ChannelAdapter(Protocol):
    def send_text(self, recipient: str, text: str, *, retry_key: str | None = None) -> bytes: ...
    def download(self, message_id: str) -> tuple[bytes, str]: ...
    def ticket_channel(self, source_type: str | None) -> str: ...
    def identity_type(self, source_type: str | None) -> str | None: ...


class LineAdapter:
    def send_text(self, recipient: str, text: str, *, retry_key: str | None = None) -> bytes:
        return line_client.push(recipient, text, retry_key=retry_key)

    def download(self, message_id: str) -> tuple[bytes, str]:
        return line_client.content(message_id)

    def ticket_channel(self, source_type: str | None) -> str:
        return "line_group" if source_type in {"group", "room"} else "line_oa"

    def identity_type(self, source_type: str | None) -> str | None:
        return "line_user_id" if source_type == "user" else None


_ADAPTERS: dict[str, ChannelAdapter] = {"line": LineAdapter()}


def get_channel_adapter(channel: str) -> ChannelAdapter:
    try:
        return _ADAPTERS[channel]
    except KeyError:
        raise ChannelAdapterNotFound(f"No channel adapter registered for {channel!r}") from None
