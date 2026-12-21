import asyncio
import json
import logging
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlmodel import Session
from app.config import Settings, get_settings
from app.db import engine
from app.models import Event

logger = logging.getLogger(__name__)


class ThreadsAPIError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class ThreadsClient:
    def __init__(self, settings: Settings | None = None, client: httpx.AsyncClient | None = None,
                 account_id: int | None = None):
        self.settings = settings or get_settings()
        self.client = client or httpx.AsyncClient(timeout=30)
        self._owns_client = client is None
        self.account_id = account_id
        self._secrets: set[str] = {self.settings.threads_client_secret}

    async def __aenter__(self) -> 'ThreadsClient':
        return self

    async def __aexit__(self, *args: object) -> None:
        if self._owns_client:
            await self.client.aclose()

    def _redact(self, value: str) -> str:
        for secret in self._secrets:
            if secret:
                value = value.replace(secret, '[REDACTED]')
        return value

    def _event(self, message: str, body: str = '') -> None:
        safe_body = self._redact(body)
        # Error payloads may contain unknown credentials; keep Meta's error fields only.
        try:
            parsed = json.loads(safe_body)
            error = parsed.get('error', {}) if isinstance(parsed, dict) else {}
            if isinstance(error, dict):
                safe_body = json.dumps({k: error[k] for k in ('message', 'type', 'code', 'error_subcode', 'fbtrace_id') if k in error}, ensure_ascii=False)
            else:
                safe_body = json.dumps({'error': str(error)})
        except (ValueError, TypeError):
            safe_body = '[non-JSON response omitted]'
        message = self._redact(message)
        logger.error(json.dumps({'ts': __import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(), 'level': 'error', 'event': 'threads_api_error', 'account_id': self.account_id, 'message': message}, ensure_ascii=False))
        with Session(engine) as session:
            session.add(Event(level='error', account_id=self.account_id, message=message, payload=safe_body))
            session.commit()

    async def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        # Never replay a POST: a timeout can happen after Meta accepted it.
        attempts = 3 if method == 'GET' else 1
        for attempt in range(attempts):
            try:
                response = await self.client.request(method, url, timeout=30, **kwargs)
            except httpx.RequestError as exc:
                if attempt + 1 < attempts:
                    await asyncio.sleep(2 ** attempt)
                    continue
                self._event('Threads network error', type(exc).__name__)
                raise ThreadsAPIError('Threads network error; outcome may be unknown') from exc
            if response.status_code >= 500 and attempt + 1 < attempts:
                await asyncio.sleep(2 ** attempt)
                continue
            if response.is_error:
                self._event(f'Threads HTTP {response.status_code}', response.text)
                raise ThreadsAPIError(f'Threads HTTP {response.status_code}', response.status_code)
            try:
                result = response.json()
                if not isinstance(result, dict):
                    raise ValueError('expected JSON object')
                return result
            except ValueError as exc:
                self._event('Unexpected Threads response', response.text)
                raise ThreadsAPIError('Unexpected Threads response: expected JSON object') from exc
        raise AssertionError('unreachable')

    def _required(self, data: dict[str, Any], key: str) -> Any:
        if key not in data or data[key] is None:
            self._event(f'Unexpected Threads response: missing {key}', json.dumps(data, ensure_ascii=False))
            raise ThreadsAPIError(f'Unexpected Threads response: missing {key}')
        return data[key]

    def build_oauth_url(self, state: str) -> str:
        return 'https://threads.net/oauth/authorize?' + urlencode({'client_id': self.settings.threads_client_id, 'redirect_uri': self.settings.threads_redirect_uri, 'scope': 'threads_basic,threads_content_publish,threads_manage_insights', 'response_type': 'code', 'state': state})

    async def exchange_code(self, code: str) -> dict[str, Any]:
        self._secrets.add(code)
        short = await self._request('POST', 'https://graph.threads.net/oauth/access_token', data={'client_id': self.settings.threads_client_id, 'client_secret': self.settings.threads_client_secret, 'grant_type': 'authorization_code', 'redirect_uri': self.settings.threads_redirect_uri, 'code': code})
        token = str(self._required(short, 'access_token'))
        self._secrets.add(token)
        result = await self._request('GET', 'https://graph.threads.net/access_token', params={'grant_type': 'th_exchange_token', 'client_secret': self.settings.threads_client_secret, 'access_token': token})
        self._secrets.add(str(self._required(result, 'access_token')))
        self._required(result, 'expires_in')
        return result

    async def refresh_long_lived(self, token: str) -> dict[str, Any]:
        self._secrets.add(token)
        result = await self._request('GET', 'https://graph.threads.net/refresh_access_token', params={'grant_type': 'th_refresh_token', 'access_token': token})
        self._required(result, 'access_token')
        self._required(result, 'expires_in')
        return result

    async def get_me(self, token: str) -> dict[str, Any]:
        self._secrets.add(token)
        result = await self._request('GET', 'https://graph.threads.net/v1.0/me', params={'fields': 'id,username', 'access_token': token})
        self._required(result, 'id')
        self._required(result, 'username')
        return result

    async def create_text_container(self, user_id: str, token: str, text: str) -> str:
        self._secrets.add(token)
        result = await self._request('POST', f'https://graph.threads.net/v1.0/{user_id}/threads', data={'media_type': 'TEXT', 'text': text, 'access_token': token})
        return str(self._required(result, 'id'))

    async def publish_container(self, user_id: str, token: str, creation_id: str) -> str:
        self._secrets.add(token)
        result = await self._request('POST', f'https://graph.threads.net/v1.0/{user_id}/threads_publish', data={'creation_id': creation_id, 'access_token': token})
        return str(self._required(result, 'id'))

    async def get_insights(self, post_id: str, token: str) -> dict[str, Any]:
        self._secrets.add(token)
        return await self._request('GET', f'https://graph.threads.net/v1.0/{post_id}/insights', params={'metric': 'views,likes,replies,reposts,quotes', 'access_token': token})

    async def publish_text(self, user_id: str, token: str, text: str) -> str:
        creation_id = await self.create_text_container(user_id, token, text)
        try:
            async with asyncio.timeout(30):
                while True:
                    data = await self._request('GET', f'https://graph.threads.net/v1.0/{creation_id}', params={'fields': 'status', 'access_token': token})
                    status = self._required(data, 'status')
                    if status == 'FINISHED':
                        break
                    if status in ('ERROR', 'EXPIRED'):
                        self._event(f'Container status: {status}', json.dumps(data))
                        raise ThreadsAPIError(f'Container status: {status}')
                    if status not in ('IN_PROGRESS',):
                        self._event('Unexpected container status', json.dumps(data))
                        raise ThreadsAPIError(f'Unexpected container status: {status}')
                    await asyncio.sleep(2)
        except TimeoutError as exc:
            self._event('Container status polling timed out')
            raise ThreadsAPIError('Container status polling timed out') from exc
        return await self.publish_container(user_id, token, creation_id)
