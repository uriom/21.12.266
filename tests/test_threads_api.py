import httpx
import pytest
from cryptography.fernet import Fernet, InvalidToken
from app.config import Settings
from app import crypto
from app.threads_api import ThreadsAPIError, ThreadsClient


@pytest.fixture
def settings():
    return Settings(_env_file=None, fernet_key=Fernet.generate_key().decode(), threads_client_id='client', threads_client_secret='secret')


def test_crypto_roundtrip(monkeypatch, settings):
    monkeypatch.setattr(crypto, 'get_settings', lambda: settings)
    encrypted = crypto.encrypt_token('secret-token')
    assert 'secret-token' not in encrypted
    assert crypto.decrypt_token(encrypted) == 'secret-token'


def test_crypto_wrong_key(monkeypatch, settings):
    monkeypatch.setattr(crypto, 'get_settings', lambda: settings)
    encrypted = crypto.encrypt_token('secret-token')
    settings.fernet_key = Fernet.generate_key().decode()
    with pytest.raises(InvalidToken):
        crypto.decrypt_token(encrypted)


def test_oauth_url(settings):
    client = ThreadsClient(settings)
    url = client.build_oauth_url('abc')
    assert url.startswith('https://threads.net/oauth/authorize?')
    assert 'state=abc' in url and 'threads_content_publish' in url


@pytest.mark.asyncio
async def test_publish_text(settings):
    calls = []
    def handler(req):
        calls.append((req.method, req.url.path))
        if req.url.path.endswith('/threads'):
            return httpx.Response(200, json={'id': 'container'})
        if req.url.path.endswith('/container'):
            return httpx.Response(200, json={'status': 'FINISHED'})
        return httpx.Response(200, json={'id': 'post'})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = ThreadsClient(settings, http)
        assert await client.publish_text('123', 'token', 'привет') == 'post'
    assert calls == [('POST', '/v1.0/123/threads'), ('GET', '/v1.0/container'), ('POST', '/v1.0/123/threads_publish')]


@pytest.mark.asyncio
@pytest.mark.parametrize('status', ['ERROR', 'EXPIRED', 'UNEXPECTED'])
async def test_no_publish_on_bad_container(settings, status, monkeypatch):
    calls = []
    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(200, json={'id': 'c'} if req.method == 'POST' else {'status': status})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = ThreadsClient(settings, http)
        monkeypatch.setattr(client, '_event', lambda *args: None)
        with pytest.raises(ThreadsAPIError):
            await client.publish_text('123', 'token', 'привет')
    assert not any('threads_publish' in path for path in calls)


@pytest.mark.asyncio
async def test_4xx_not_retried(settings, monkeypatch):
    calls = []
    def handler(req):
        calls.append(req)
        return httpx.Response(401, json={'error': {'message': 'invalid token'}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = ThreadsClient(settings, http)
        monkeypatch.setattr(client, '_event', lambda *args: None)
        with pytest.raises(ThreadsAPIError) as error:
            await client.get_me('token')
    assert error.value.status_code == 401 and len(calls) == 1


@pytest.mark.asyncio
async def test_get_5xx_retried(settings, monkeypatch):
    calls = []
    def handler(req):
        calls.append(req)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, json={'id': '1', 'username': 'x'})
    async def no_sleep(_): pass
    monkeypatch.setattr('app.threads_api.asyncio.sleep', no_sleep)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = ThreadsClient(settings, http)
        assert (await client.get_me('token'))['id'] == '1'
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_post_not_retried_after_5xx(settings, monkeypatch):
    calls = []
    def handler(req):
        calls.append(req)
        return httpx.Response(503)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = ThreadsClient(settings, http)
        monkeypatch.setattr(client, '_event', lambda *args: None)
        with pytest.raises(ThreadsAPIError):
            await client.publish_container('123', 'token', 'container')
    assert len(calls) == 1
