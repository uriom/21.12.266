from contextlib import asynccontextmanager
from fastapi import FastAPI
from sqlmodel import Session, select, func
from app.db import engine, init_db
from app.models import Account


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(lifespan=lifespan)


@app.get('/api/health')
def health() -> dict[str, bool | int]:
    with Session(engine) as session:
        active = session.exec(select(func.count()).select_from(Account).where(Account.status == 'active')).one()
    return {'ok': True, 'scheduler_alive': False, 'accounts_active': active}
