from datetime import datetime, timezone
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Account(SQLModel, table=True):
    __tablename__ = 'accounts'
    id: int | None = Field(default=None, primary_key=True)
    label: str
    threads_user_id: str = Field(unique=True, index=True)
    username: str
    access_token_enc: str
    token_expires_at: datetime
    niche: str
    persona: str
    language: str = 'ru'
    posts_per_day: int = 2
    active_hours: str = '9-23'
    timezone: str = 'Europe/Moscow'
    status: str = 'paused'
    autopilot: bool = True
    last_post_at: datetime | None = None
    next_post_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Topic(SQLModel, table=True):
    __tablename__ = 'topics'
    id: int | None = Field(default=None, primary_key=True)
    niche: str = Field(index=True)
    text: str
    source: str | None = None
    used_count: int = 0
    last_used_at: datetime | None = None


class Post(SQLModel, table=True):
    __tablename__ = 'posts'
    id: int | None = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key='accounts.id', index=True)
    topic_id: int | None = Field(default=None, foreign_key='topics.id')
    status: str = 'draft'
    text: str
    hook: str | None = None
    hashtags: str = '[]'
    llm_model: str | None = None
    llm_raw: str | None = None
    validation_errors: str | None = None
    idempotency_key: str = Field(unique=True)
    scheduled_for: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Publication(SQLModel, table=True):
    __tablename__ = 'publications'
    id: int | None = Field(default=None, primary_key=True)
    post_id: int = Field(foreign_key='posts.id', unique=True)
    threads_post_id: str = Field(unique=True)
    published_at: datetime = Field(default_factory=utcnow)
    raw_response: str


class Insight(SQLModel, table=True):
    __tablename__ = 'insights'
    id: int | None = Field(default=None, primary_key=True)
    threads_post_id: str = Field(index=True)
    likes: int = 0
    replies: int = 0
    reposts: int = 0
    quotes: int = 0
    views: int = 0
    fetched_at: datetime = Field(default_factory=utcnow)


class Event(SQLModel, table=True):
    __tablename__ = 'events'
    id: int | None = Field(default=None, primary_key=True)
    at: datetime = Field(default_factory=utcnow)
    level: str
    account_id: int | None = Field(default=None, foreign_key='accounts.id')
    message: str
    payload: str | None = None
