"""Preserve the existing WRK wire format using disposable API fixtures."""
from datetime import datetime
from io import BytesIO
from uuid import uuid4

from sqlalchemy import func, select

from test_tickets import capture
from app.db.models.channel_message import ChannelMessage
from app.db.models.ticket_attachment import TicketAttachment
from app.db.models.ticket import Ticket
from app.db.models.work_category import TicketWorklog
from app.jobs.line_worker import process_one
from app.services.line_client import LineClientError


def test_create_worklog_internal_and_public(capture):
    client, _, _, context, _ = capture
    created = client.post('/api/v1/tickets', json=context | {'subject': 'Legacy WRK', 'channel': 'phone'}).json()
    path = f"/api/v1/tickets/{created['id']}/worklogs"
    for payload in ({'message': 'Internal note for team only', 'is_internal': True},
                    {'message': 'Public reply to customer', 'is_internal': False, 'channel': 'portal'}):
        response = client.post(path, json=payload)
        assert response.status_code == 201, response.text
        assert response.json()['message'] == payload['message']
        assert response.json()['is_internal'] is payload['is_internal']
    assert len(client.get(path).json()) == 2


def test_worklog_validation_empty_message(capture):
    client, _, _, _, _ = capture
    row = client.post('/api/v1/tickets', json={'subject': 'Draft', 'save_as_draft': True}).json()
    path = f"/api/v1/tickets/{row['id']}/worklogs"
    assert client.post(path, json={'message': '   ', 'is_internal': True}).status_code == 422
    # Public replies must explicitly record their actual channel, never infer intake.
    assert client.post(path, json={'message': 'Reply', 'is_internal': False}).status_code == 422


def test_create_public_reply_with_line_channel_queues_real_delivery(capture, monkeypatch):
    client, _, factory, _, _ = capture
    monkeypatch.setattr('app.api.v1.endpoints.work_category.settings.LINE_CHANNEL_ACCESS_TOKEN', 'unit-test-token')
    row = client.post('/api/v1/tickets', json={'subject': 'Draft', 'save_as_draft': True}).json()
    with factory() as db:
        db.add(ChannelMessage(channel='line', event_id=f'in-{uuid4()}', source_id='U_TEST_RECIPIENT',
            source_type='user', direction='in', message_type='text', body='ช่วยตรวจสอบ',
            metadata_json={'type': 'message'}, ticket_id=row['id'], status='done', created_at=datetime.utcnow()))
        db.commit()
    response = client.post(f"/api/v1/tickets/{row['id']}/worklogs",
                           json={'message': 'แจ้งอัปเดตผ่าน LINE OA', 'is_internal': False, 'channel': 'line_oa'})
    assert response.status_code == 201, response.text
    assert response.json()['channel'] == 'line_oa'
    with factory() as db:
        queued = db.scalar(select(ChannelMessage).where(ChannelMessage.direction == 'out'))
        assert queued.source_id == 'U_TEST_RECIPIENT'
        assert queued.body == 'แจ้งอัปเดตผ่าน LINE OA' and queued.status == 'queued'
        assert queued.metadata_json['worklog_id'] == response.json()['id']
        assert queued.metadata_json['retry_key']
    timeline = client.get(f"/api/v1/tickets/{row['id']}/timeline").json()['items']
    worklog = next(event for event in timeline if event.get('id') == f"worklog-{response.json()['id']}")
    assert worklog['delivery_status'] == 'queued'


def test_line_public_reply_requires_recipient_and_access_token(capture, monkeypatch):
    client, _, _, _, _ = capture
    row = client.post('/api/v1/tickets', json={'subject': 'Draft', 'save_as_draft': True}).json()
    path = f"/api/v1/tickets/{row['id']}/worklogs"
    payload = {'message': 'ตอบกลับ', 'is_internal': False, 'channel': 'line_oa'}
    monkeypatch.setattr('app.api.v1.endpoints.work_category.settings.LINE_CHANNEL_ACCESS_TOKEN', 'unit-test-token')
    assert client.post(path, json=payload).status_code == 409
    monkeypatch.setattr('app.api.v1.endpoints.work_category.settings.LINE_CHANNEL_ACCESS_TOKEN', None)
    assert client.post(path, json=payload).status_code == 503


def test_line_worker_delivers_queued_public_reply_once(capture, monkeypatch):
    client, _, factory, _, _ = capture
    monkeypatch.setattr('app.api.v1.endpoints.work_category.settings.LINE_CHANNEL_ACCESS_TOKEN', 'unit-test-token')
    ticket = client.post('/api/v1/tickets', json={'subject': 'LINE reply', 'save_as_draft': True}).json()
    with factory() as db:
        db.add(ChannelMessage(channel='line', event_id=f'in-{uuid4()}', source_id='U_TEST_RECIPIENT',
            source_type='user', direction='in', message_type='text', body='สอบถาม',
            metadata_json={'type': 'message'}, ticket_id=ticket['id'], status='done', created_at=datetime.utcnow()))
        db.commit()
    response = client.post(f"/api/v1/tickets/{ticket['id']}/worklogs",
        json={'message': 'รับเรื่องแล้ว', 'is_internal': False, 'channel': 'line_oa'})
    assert response.status_code == 201, response.text
    pushed = []
    monkeypatch.setattr('app.services.line_client.push', lambda recipient, text, *, retry_key=None:
        pushed.append((recipient, text, retry_key)))
    with factory() as db:
        assert process_one(db) is True
        assert process_one(db) is False
        queued = db.scalar(select(ChannelMessage).where(ChannelMessage.direction == 'out'))
        assert queued.status == 'done' and queued.attempts == 0
        assert queued.processed_at is not None
    assert pushed == [('U_TEST_RECIPIENT', 'รับเรื่องแล้ว', pushed[0][2])]
    assert pushed[0][2]


def test_line_worker_retries_outbound_five_times_with_same_idempotency_key(capture, monkeypatch):
    client, _, factory, _, _ = capture
    monkeypatch.setattr('app.api.v1.endpoints.work_category.settings.LINE_CHANNEL_ACCESS_TOKEN', 'unit-test-token')
    ticket = client.post('/api/v1/tickets', json={'subject': 'LINE retry', 'save_as_draft': True}).json()
    with factory() as db:
        db.add(ChannelMessage(channel='line', event_id=f'in-{uuid4()}', source_id='U_TEST_RECIPIENT',
            source_type='user', direction='in', message_type='text', body='สอบถาม',
            metadata_json={'type': 'message'}, ticket_id=ticket['id'], status='done', created_at=datetime.utcnow()))
        db.commit()
    response = client.post(f"/api/v1/tickets/{ticket['id']}/worklogs",
        json={'message': 'ตอบกลับซ้ำอย่างปลอดภัย', 'is_internal': False, 'channel': 'line_oa'})
    assert response.status_code == 201, response.text
    retry_keys = []
    def unavailable(recipient, text, *, retry_key=None):
        retry_keys.append(retry_key)
        raise LineClientError('temporary network error')
    monkeypatch.setattr('app.services.line_client.push', unavailable)
    with factory() as db:
        for attempt in range(5):
            if attempt:
                outbound = db.scalar(select(ChannelMessage).where(ChannelMessage.direction == 'out'))
                outbound.next_attempt_at = None; db.commit()
            assert process_one(db) is True
        outbound = db.scalar(select(ChannelMessage).where(ChannelMessage.direction == 'out'))
        assert outbound.status == 'failed' and outbound.attempts == 5
        assert outbound.metadata_json['retry_key'] == retry_keys[0]
    assert len(retry_keys) == 5 and len(set(retry_keys)) == 1


def test_worker_uses_registered_adapter_for_another_channel(capture, monkeypatch):
    from app.services import channel_adapters

    _, _, factory, _, _ = capture
    class FakeAdapter:
        def __init__(self): self.sent = []
        def send_text(self, recipient, text, *, retry_key=None):
            self.sent.append((recipient, text, retry_key))
            return b''
        def download(self, message_id): return b'', 'application/octet-stream'
        def ticket_channel(self, source_type): return 'other_chat'
        def identity_type(self, source_type): return None
    adapter = FakeAdapter()
    monkeypatch.setitem(channel_adapters._ADAPTERS, 'mock-channel', adapter)
    with factory() as db:
        db.add(ChannelMessage(channel='mock-channel', event_id=f'mock-{uuid4()}', source_id='recipient-1',
            direction='out', message_type='text', body='adapter test',
            metadata_json={'retry_key': str(uuid4())}, status='queued', created_at=datetime.utcnow()))
        db.commit()
        queued = db.scalar(select(ChannelMessage).where(ChannelMessage.channel == 'mock-channel'))
        expected_key = queued.metadata_json['retry_key']
        assert process_one(db) is True
        assert queued.status == 'done'
    assert adapter.sent == [('recipient-1', 'adapter test', expected_key)]


def test_line_worker_downloads_image_to_private_case_storage(capture, monkeypatch):
    from PIL import Image
    from app.services import attachment_storage

    _, _, factory, _, _ = capture
    with factory() as db:
        db.add(ChannelMessage(channel='line', event_id=f'in-{uuid4()}', message_id='image-1',
            source_id='U_TEST_RECIPIENT', source_type='user', direction='in', message_type='image',
            metadata_json={'type': 'message', 'message': {'id': 'image-1', 'type': 'image'}},
            status='queued', created_at=datetime.utcnow()))
        db.commit()
    image = Image.new('RGB', (8, 8), color='red')
    buffer = BytesIO(); image.save(buffer, format='PNG'); payload = buffer.getvalue()
    monkeypatch.setattr('app.services.line_client.content', lambda message_id: (payload, 'image/png'))
    stored = []
    monkeypatch.setattr(attachment_storage, 'put_object', lambda key, stream, size, mime: stored.append((key, size, mime)))
    with factory() as db:
        assert process_one(db) is True
        inbound = db.scalar(select(ChannelMessage).where(ChannelMessage.message_id == 'image-1'))
        attachment = db.scalar(select(TicketAttachment).where(TicketAttachment.ticket_id == inbound.ticket_id))
        assert inbound.status == 'done'
        assert attachment.original_name == 'line-image-image-1.png'
        assert attachment.content_type == 'image/png' and attachment.size_bytes == len(payload)
        assert attachment.stored_name.startswith(f"minio/{inbound.ticket_id}/")
    assert len(stored) == 2  # original and private thumbnail


def test_attachment_retry_keeps_case_without_duplicate_worklog(capture, monkeypatch):
    from PIL import Image
    from app.services import attachment_storage

    _, _, factory, _, _ = capture
    with factory() as db:
        db.add(ChannelMessage(channel='line', event_id=f'in-{uuid4()}', message_id='image-retry',
            source_id='U_TEST_RECIPIENT', source_type='user', direction='in', message_type='image',
            metadata_json={'type': 'message', 'message': {'id': 'image-retry', 'type': 'image'}},
            status='queued', created_at=datetime.utcnow()))
        db.commit()
    monkeypatch.setattr('app.services.line_client.content', lambda message_id: (_ for _ in ()).throw(
        LineClientError('temporary LINE content error')))
    with factory() as db:
        assert process_one(db) is True
        inbound = db.scalar(select(ChannelMessage).where(ChannelMessage.message_id == 'image-retry'))
        ticket_id = inbound.ticket_id
        assert inbound.status == 'queued' and ticket_id is not None
        assert db.scalar(select(func.count()).select_from(Ticket).where(Ticket.id == ticket_id)) == 1
        assert db.scalar(select(func.count()).select_from(TicketWorklog).where(TicketWorklog.ticket_id == ticket_id)) == 1
        inbound.next_attempt_at = None; db.commit()
    image = Image.new('RGB', (8, 8), color='blue')
    buffer = BytesIO(); image.save(buffer, format='PNG'); payload = buffer.getvalue()
    monkeypatch.setattr('app.services.line_client.content', lambda message_id: (payload, 'image/png'))
    monkeypatch.setattr(attachment_storage, 'put_object', lambda *args: None)
    with factory() as db:
        assert process_one(db) is True
        inbound = db.scalar(select(ChannelMessage).where(ChannelMessage.message_id == 'image-retry'))
        assert inbound.status == 'done' and inbound.ticket_id == ticket_id
        assert db.scalar(select(func.count()).select_from(Ticket).where(Ticket.id == ticket_id)) == 1
        assert db.scalar(select(func.count()).select_from(TicketWorklog).where(TicketWorklog.ticket_id == ticket_id)) == 1
        assert db.scalar(select(func.count()).select_from(TicketAttachment).where(TicketAttachment.ticket_id == ticket_id)) == 1


def test_admin_can_list_and_requeue_failed_line_message(capture, monkeypatch):
    from fastapi import status

    client, _, factory, _, _ = capture
    failed_id = f'failed-{uuid4()}'
    with factory() as db:
        failed = ChannelMessage(channel='line', event_id=failed_id, source_id='U_REDACTED',
            source_type='user', direction='out', message_type='text', body='retry this reply',
            metadata_json={'retry_key': 'stable-retry-key', 'private': 'not returned'},
            status='failed', attempts=5, last_error='content API error', created_at=datetime.utcnow())
        queued = ChannelMessage(channel='line', event_id=f'queued-{uuid4()}', direction='out',
            message_type='text', body='reply', metadata_json={'retry_key': 'stable-key'},
            status='queued', attempts=0, created_at=datetime.utcnow())
        db.add_all([failed, queued]); db.commit(); failed_id = failed.id

    listed = client.get('/api/v1/admin/line-messages/failed')
    assert listed.status_code == 200
    page = listed.json()
    assert page['total'] == 1 and len(page['items']) == 1
    assert page['items'][0]['id'] == failed_id
    assert page['items'][0]['attempts'] == 5
    assert page['items'][0]['last_error'] == 'content API error'
    assert 'metadata_json' not in page['items'][0] and 'source_id' not in page['items'][0]

    retried = client.post(f'/api/v1/admin/line-messages/{failed_id}/retry')
    assert retried.status_code == status.HTTP_202_ACCEPTED, retried.text
    assert retried.json() == {'id': failed_id, 'status': 'queued'}
    with factory() as db:
        row = db.get(ChannelMessage, failed_id)
        assert row.status == 'queued' and row.attempts == 0
        assert row.next_attempt_at is None and row.last_error is None and row.processed_at is None
        assert row.metadata_json['retry_key'] == 'stable-retry-key'

    sent = []
    monkeypatch.setattr('app.services.line_client.push', lambda recipient, text, *, retry_key=None:
        sent.append((recipient, text, retry_key)))
    with factory() as db:
        assert process_one(db) is True
        row = db.get(ChannelMessage, failed_id)
        assert row.status == 'done' and row.attempts == 0 and row.processed_at is not None
    assert sent == [('U_REDACTED', 'retry this reply', 'stable-retry-key')]
    assert client.get('/api/v1/admin/line-messages/failed').json()['total'] == 0
    assert client.post(f'/api/v1/admin/line-messages/{failed_id}/retry').status_code == 409


def test_non_admin_cannot_view_or_retry_failed_line_message(capture):
    client, app, factory, _, _ = capture
    from app.api.deps import get_current_user
    with factory() as db:
        row = ChannelMessage(channel='line', event_id=f'failed-{uuid4()}', direction='out',
            message_type='text', body='reply', status='failed', attempts=5, created_at=datetime.utcnow())
        db.add(row); db.commit(); message_id = row.id
    from types import SimpleNamespace
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=999, role=SimpleNamespace(name='Agent'))
    assert client.get('/api/v1/admin/line-messages/failed').status_code == 403
    assert client.post(f'/api/v1/admin/line-messages/{message_id}/retry').status_code == 403


def test_admin_can_read_line_quota_and_estimated_remaining(capture, monkeypatch):
    client, _, _, _, _ = capture
    monkeypatch.setattr('app.services.line_client.message_quota', lambda: {'type': 'limited', 'value': 200})
    monkeypatch.setattr('app.services.line_client.message_quota_consumption', lambda: {'totalUsage': 63})

    response = client.get('/api/v1/admin/line-messages/quota')
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload['type'] == 'limited'
    assert payload['limit'] == 200 and payload['used'] == 63
    assert payload['remaining_estimate'] == 137
    assert payload['usage_is_approximate'] is True and payload['fetched_at']


def test_line_quota_handles_unlimited_missing_token_and_non_admin(capture, monkeypatch):
    from app.services.line_client import LineClientError

    client, app, _, _, _ = capture
    monkeypatch.setattr('app.services.line_client.message_quota', lambda: {'type': 'none'})
    monkeypatch.setattr('app.services.line_client.message_quota_consumption', lambda: {'totalUsage': 12})
    unlimited = client.get('/api/v1/admin/line-messages/quota')
    assert unlimited.status_code == 200
    assert unlimited.json()['limit'] is None and unlimited.json()['remaining_estimate'] is None

    monkeypatch.setattr('app.services.line_client.message_quota', lambda: (_ for _ in ()).throw(
        LineClientError('token missing', retryable=False)))
    unavailable = client.get('/api/v1/admin/line-messages/quota')
    assert unavailable.status_code == 502 and 'token missing' not in unavailable.text

    from app.api.deps import get_current_user
    from types import SimpleNamespace
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=999, role=SimpleNamespace(name='Agent'))
    assert client.get('/api/v1/admin/line-messages/quota').status_code == 403
