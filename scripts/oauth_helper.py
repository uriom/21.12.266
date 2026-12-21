"""Interactive OAuth and one explicitly confirmed test publication."""
import asyncio
import fcntl
from pathlib import Path
import json
import secrets
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

from cryptography.fernet import Fernet
from sqlmodel import Session, select
from app.config import get_settings
from app.crypto import encrypt_token
from app.db import engine, init_db
from app.models import Account, Post, Publication, utcnow
from app.threads_api import ThreadsClient


async def main() -> None:
    settings = get_settings()
    if not all((settings.fernet_key, settings.threads_client_id, settings.threads_client_secret)):
        raise SystemExit('Set FERNET_KEY, THREADS_CLIENT_ID and THREADS_CLIENT_SECRET in .env first.')
    Fernet(settings.fernet_key.encode())
    init_db()
    state = secrets.token_urlsafe(32)
    async with ThreadsClient() as client:
        print('Open this URL in your browser:\n' + client.build_oauth_url(state))
        print('After redirect, copy the entire address from the browser (even if the page fails to load).')
        redirect = input('Redirect URL: ').strip()
        actual, expected = urlparse(redirect), urlparse(settings.threads_redirect_uri)
        if (actual.scheme, actual.netloc, actual.path) != (expected.scheme, expected.netloc, expected.path):
            raise SystemExit('Redirect URL does not match configured redirect URI.')
        query = parse_qs(actual.query)
        if query.get('state') != [state] or len(query.get('code', [])) != 1:
            raise SystemExit('OAuth state or code is invalid; restart authorization.')
        tokens = await client.exchange_code(query['code'][0])
        token = str(tokens['access_token'])
        me = await client.get_me(token)
        print(f"Connected: @{me['username']}")
        label = input('Label: ').strip()
        niche = input('Niche: ').strip()
        persona = input('Persona: ').strip()
        if not all((label, niche, persona)):
            raise SystemExit('Label, niche and persona are required.')
        with Session(engine) as session:
            account = session.exec(select(Account).where(Account.threads_user_id == str(me['id']))).first()
            if account is None:
                account = Account(label=label, niche=niche, persona=persona, threads_user_id=str(me['id']), username=str(me['username']), access_token_enc=encrypt_token(token), token_expires_at=utcnow() + timedelta(seconds=int(tokens['expires_in'])))
            else:
                account.label, account.niche, account.persona = label, niche, persona
                account.username, account.access_token_enc = str(me['username']), encrypt_token(token)
                account.token_expires_at = utcnow() + timedelta(seconds=int(tokens['expires_in']))
                account.status = 'paused'
                account.updated_at = utcnow()
            session.add(account)
            session.commit()
            session.refresh(account)
            account_id = account.id
        print('Account saved encrypted and paused. Autopilot is not implemented yet.')
        text = input('Optional test post (empty to skip): ').strip()
        if not text:
            return
        if len(text) > 500:
            raise SystemExit('Post exceeds 500 characters.')
        if input('Publish this text to Threads now? Type YES: ') != 'YES':
            return
        lock_dir = Path('.locks')
        lock_dir.mkdir(mode=0o700, exist_ok=True)
        lock = (lock_dir / f'account-{account_id}.lock').open('a')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            raise SystemExit('Another publication is running for this account.')
        with Session(engine) as session:
            post = Post(account_id=account_id, status='publishing', text=text, idempotency_key=f'{account_id}:{uuid.uuid4()}')
            session.add(post)
            session.commit()
            session.refresh(post)
            post_id = post.id
        try:
            remote_id = await client.publish_text(str(me['id']), token, text)
        except Exception:
            with Session(engine) as session:
                post = session.get(Post, post_id)
                if post:
                    post.status = 'failed'
                    post.validation_errors = 'Publication failed or outcome unknown; inspect Threads before any retry.'
                    session.add(post)
                    session.commit()
            raise
        with Session(engine) as session:
            post = session.get(Post, post_id)
            account = session.get(Account, account_id)
            if post is None or account is None:
                raise RuntimeError('Local record missing; inspect Threads before any retry.')
            post.status = 'published'
            post.updated_at = utcnow()
            account.last_post_at = utcnow()
            session.add(Publication(post_id=post_id, threads_post_id=remote_id, raw_response=json.dumps({'id': remote_id})))
            session.add(post)
            session.add(account)
            session.commit()
        lock.close()
        print(f'Published: {remote_id}')


if __name__ == '__main__':
    asyncio.run(main())
