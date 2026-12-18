from io import BytesIO
from email.message import Message
from urllib.error import HTTPError

import pytest

from app.services import line_client
from app.services.channel_adapters import ChannelAdapterNotFound, get_channel_adapter
from app.services.line_client import LineClientError


def test_push_uses_retry_key_and_treats_line_409_as_already_accepted(monkeypatch):
    monkeypatch.setattr('app.services.line_client.settings.LINE_CHANNEL_ACCESS_TOKEN', 'unit-test-token')

    def already_accepted(request, timeout):
        assert request.get_header('X-line-retry-key') == 'retry-key-123'
        assert request.get_header('Authorization') == 'Bearer unit-test-token'
        raise HTTPError(request.full_url, 409, 'duplicate retry key', {}, BytesIO(b'{"message":"already accepted"}'))

    monkeypatch.setattr(line_client, 'urlopen', already_accepted)
    assert line_client.push('U_TEST', 'hello', retry_key='retry-key-123') == b'{"message":"already accepted"}'


@pytest.mark.parametrize(('status', 'retryable'), [(503, True), (429, True), (401, False), (400, False)])
def test_line_http_errors_are_classified_for_bounded_retry(monkeypatch, status, retryable):
    monkeypatch.setattr('app.services.line_client.settings.LINE_CHANNEL_ACCESS_TOKEN', 'unit-test-token')
    monkeypatch.setattr(line_client, 'urlopen', lambda request, timeout: (_ for _ in ()).throw(
        HTTPError(request.full_url, status, 'test', {}, BytesIO(b''))))
    with pytest.raises(LineClientError) as error:
        line_client.push('U_TEST', 'hello', retry_key='retry-key-123')
    assert error.value.retryable is retryable


def test_line_content_returns_bytes_and_content_type(monkeypatch):
    monkeypatch.setattr('app.services.line_client.settings.LINE_CHANNEL_ACCESS_TOKEN', 'unit-test-token')

    class Response:
        headers = Message()
        headers['Content-Type'] = 'image/png'
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def read(self): return b'png-data'

    def fetch_content(request, timeout):
        assert request.full_url == 'https://api-data.line.me/v2/bot/message/message-1/content'
        assert request.get_header('Authorization') == 'Bearer unit-test-token'
        return Response()

    monkeypatch.setattr(line_client, 'urlopen', fetch_content)
    assert line_client.content('message-1') == (b'png-data', 'image/png')


def test_channel_registry_provides_line_adapter_and_rejects_unregistered_channel():
    assert callable(get_channel_adapter('line').send_text)
    assert callable(get_channel_adapter('line').download)
    with pytest.raises(ChannelAdapterNotFound):
        get_channel_adapter('unregistered')
