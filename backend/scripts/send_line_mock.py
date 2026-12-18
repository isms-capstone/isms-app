"""Send one signed LINE-like webhook event to local ISMS for smoke testing.

Run from the repository root with `docker compose exec app python scripts/send_line_mock.py`.
The test secret is not a LINE credential and must never be used on a real channel.
"""
import base64
import hashlib
import hmac
import json
import os
import urllib.request
from datetime import datetime, timezone
from uuid import uuid4

secret = os.getenv("LINE_CHANNEL_SECRET")
if not secret:
    raise SystemExit("ตั้ง LINE_CHANNEL_SECRET ใน .env ก่อน (ใช้ค่า test สำหรับ mock ได้)")

payload = {
    "destination": "U_ISMS_MOCK_DESTINATION",
    "events": [{
        "type": "message", "mode": "active", "timestamp": int(datetime.now(timezone.utc).timestamp() * 1000),
        "webhookEventId": "mock-" + uuid4().hex, "deliveryContext": {"isRedelivery": False},
        "source": {"type": "user", "userId": "U_ISMS_MOCK_CONTACT"},
        "replyToken": "00000000000000000000000000000000", "message": {
            "id": "mock-message-" + uuid4().hex, "type": "text",
            "text": "[MOCK] ทดสอบรับเคสจาก LINE OA " + datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
    }]
}
raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
signature = base64.b64encode(hmac.new(secret.encode(), raw, hashlib.sha256).digest()).decode()
request = urllib.request.Request("http://127.0.0.1:3000/api/v1/webhooks/line", data=raw,
    headers={"Content-Type": "application/json", "X-Line-Signature": signature}, method="POST")
with urllib.request.urlopen(request, timeout=3) as response:
    print("HTTP", response.status, response.read().decode())
