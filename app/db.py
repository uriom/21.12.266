from collections.abc import Iterator
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine
from app.config import get_settings

engine = create_engine(get_settings().database_url, connect_args={'check_same_thread': False})


@event.listens_for(engine, 'connect')
def sqlite_setup(connection: object, record: object) -> None:
    cursor = connection.cursor()  # type: ignore[attr-defined]
    cursor.execute('PRAGMA journal_mode=WAL')
    cursor.execute('PRAGMA foreign_keys=ON')
    cursor.close()


def init_db() -> None:
    import app.models  # noqa: F401
    SQLModel.metadata.create_all(engine)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
