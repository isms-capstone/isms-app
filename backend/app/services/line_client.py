"""Small LINE Messaging API adapter; credentials are read only from environment."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from app.core.config import settings

API = "https://api.line.me/v2/bot"
CONTENT_API = "https://api-data.line.me/v2/bot"


class LineClientError(RuntimeError):
    def __init__(self, message, *, retryable=True):
        super().__init__(message)
        self.retryable = retryable


def _request(path, *, method="GET", body=None, retry_key=None, include_content_type=False, base_url=API):
    token = settings.LINE_CHANNEL_ACCESS_TOKEN or ""
    if not token:
        raise LineClientError("LINE access token is not configured", retryable=False)
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    if retry_key:
        headers["X-Line-Retry-Key"] = retry_key
    req = Request(base_url + path, data=data, method=method, headers=headers)
    try:
        with urlopen(req, timeout=8) as response:
            payload = response.read()
            return (payload, response.headers.get_content_type()) if include_content_type else payload
    except HTTPError as exc:
        # LINE returns 409 when this exact push was accepted earlier with the
        # same retry key; treat that response as an idempotent success.
        if exc.code == 409 and retry_key:
            return exc.read()
        retryable = exc.code in {408, 425, 429, 500, 502, 503, 504}
        raise LineClientError(f"LINE API request failed: {exc.code}", retryable=retryable) from exc
    except (URLError, TimeoutError) as exc:
        raise LineClientError("LINE API request failed: network") from exc


def reply(reply_token, text):
    return _request("/message/reply", method="POST", body={
        "replyToken": reply_token, "messages": [{"type": "text", "text": text[:5000]}]})


def push(to, text, *, retry_key=None):
    return _request("/message/push", method="POST", body={
        "to": to, "messages": [{"type": "text", "text": text[:5000]}]}, retry_key=retry_key)


def content(message_id):
    return _request(f"/message/{message_id}/content", include_content_type=True, base_url=CONTENT_API)


def message_quota():
    """Return this channel's current monthly message limit from LINE."""
    return json.loads(_request("/message/quota"))


def message_quota_consumption():
    """Return the current month's LINE message consumption."""
    return json.loads(_request("/message/quota/consumption"))
