# P2 LINE local mock QA

This checks the LINE webhook and durable inbox worker without contacting LINE or using real OA credentials. Run only against a local development database.

The automated checks also cover duplicate webhook IDs, invalid signatures, the ten-minute same-sender case grouping rule, queued public replies, worker delivery retries/idempotency, and saving an inbound image into private MinIO storage:

```powershell
cd C:\Capstone\isms\backend
..\.venv\Scripts\python.exe -m pytest tests/test_worklog.py tests/test_line_webhook.py tests/test_line_client.py -q
```

These tests mock only the external LINE API and object-storage calls. They do not send messages to the real OA.

## Start the local services

From `C:\Capstone\isms` in PowerShell:

```powershell
docker compose up -d --wait db minio
docker compose build app
$env:LINE_CHANNEL_SECRET = 'local-line-mock-secret'
docker compose up -d --force-recreate --wait app line-worker
```

The mock secret is only set in the current PowerShell process. Do not copy this value into production or use it for a real LINE webhook.

## Send a mock message

```powershell
.\.venv\Scripts\python.exe backend\scripts\line_mock.py --duplicate --text '[MOCK QA] LINE intake test'
docker compose logs --tail 30 line-worker
```

Expected webhook responses are `200 {"accepted":1}` then `200 {"accepted":0}`. The worker log should say the event was linked to a ticket. In the signed-in frontend, open `/cases` and search for `[MOCK QA] LINE intake test`.

Send a second message from the same simulated sender within ten minutes to verify that both messages appear on one open case:

```powershell
.\.venv\Scripts\python.exe backend\scripts\line_mock.py --source-id U_MOCK_GROUP_QA --text '[MOCK QA] follow-up'
```

## Verify that a queued message survives a worker restart

```powershell
docker compose stop line-worker
.\.venv\Scripts\python.exe backend\scripts\line_mock.py --source-id U_MOCK_RESTART_QA --text '[MOCK QA] queued during worker restart'
docker compose start line-worker
docker compose logs --tail 30 line-worker
```

Expected: the webhook accepts the event while the worker is stopped; once the worker starts, it links the event to a case. The queue is stored in MariaDB, not process memory.

## Real OA prerequisites

For real inbound messages, use the Channel Secret in the backend environment and a public HTTPS webhook URL that LINE can reach. For real outbound replies and file downloads, the backend also needs the LINE Channel Access Token. A public reply is queued only when its ticket has a matching LINE recipient from an inbound event; the timeline reports `queued`, `done`, or `failed` delivery status. Do not put either credential in frontend settings or commit them to Git. Real OA checks can consume the account's message quota.

Mock messages create real local test rows/cases. Keep them clearly marked with `[MOCK QA]`; do not send these commands against a shared or production database.
