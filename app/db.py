import asyncio
import os
import time

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.environ.get("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL env var not set")

# Per server process: 4 workers x 20 stays under Postgres's default limit of 100.
POOL_SIZE = 20
engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=POOL_SIZE, max_overflow=0)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def wait_for_db(max_attempts: int = 30, sleep_s: float = 1.0) -> None:
    last_exc = None
    for _ in range(max_attempts):
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql("SELECT 1")
            return
        except Exception as exc:
            last_exc = exc
            time.sleep(sleep_s)
    raise RuntimeError(f"Database not ready after {max_attempts} attempts: {last_exc}")


# Requests queue here, without using a thread, until a connection is free. If they
# queued inside the pool instead, waiting requests could take every thread while the
# requests holding the connections needed a thread to finish, and the server would hang.
_connection_slots = asyncio.Semaphore(POOL_SIZE)


async def get_db():
    async with _connection_slots:
        db = SessionLocal()
        try:
            yield db
        finally:
            await run_in_threadpool(db.close)
