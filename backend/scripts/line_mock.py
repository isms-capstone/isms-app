"""Send a signed simulated LINE webhook to local ISMS for QA (no LINE credentials)."""
import argparse
import base64
import hashlib
import hmac
import json
from urllib.request import Request, urlopen
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:3000/api/v1/webhooks/line")
    parser.add_argument("--secret", default="local-line-mock-secret")
    parser.add_argument("--source-id", default="U_MOCK_LINE_USER")
    parser.add_argument("--text", default="[MOCK] ทดสอบแจ้งปัญหา ExamPlus")
    parser.add_argument("--duplicate", action="store_true", help="send identical event twice")
    args = parser.parse_args()
    body = json.dumps({"destination": "U_MOCK_BOT", "events": [{
        "type": "message", "mode": "active", "timestamp": 0,
        "webhookEventId": "mock-" + uuid4().hex,
        "source": {"type": "user", "userId": args.source_id},
        "replyToken": "00000000000000000000000000000000",
        "message": {"id": "mock-message-" + uuid4().hex, "type": "text", "text": args.text},
    }]}).encode()
    signature = base64.b64encode(hmac.new(args.secret.encode(), body, hashlib.sha256).digest()).decode()
    for _ in range(2 if args.duplicate else 1):
        req = Request(args.url, data=body, headers={"Content-Type": "application/json", "X-Line-Signature": signature})
        with urlopen(req, timeout=5) as response:
            print(response.status, response.read().decode())


if __name__ == "__main__":
    main()
