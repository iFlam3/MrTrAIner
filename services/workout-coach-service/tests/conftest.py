import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from workout_coach.consumer import RepEvent

T0 = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


@pytest.fixture
def anyio_backend():
    # psycopg en modo async no funciona con el ProactorEventLoop que Windows usa por defecto.
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


def rep(n: int, *, at: float | None = None, session: str = "a" * 32, exercise: str = "squat", duration: float = 2.0,
        primary: tuple[float, float] = (90.0, 170.0), valid: bool = True) -> RepEvent:
    """Repetición como la publica pose-ml. `at`: segundos desde T0 al final de la repetición (por defecto, una cada 3 s)."""
    return RepEvent(session_id=session, ts=T0 + timedelta(seconds=3.0 * n if at is None else at), exercise=exercise,
                    label={"squat": "Sentadilla", "curl": "Curl de bíceps"}.get(exercise, exercise), n=n, valid=valid,
                    faults=[] if valid else ["Baja más: lleva los muslos al menos a la paralela"],
                    duration_s=duration, stats={"primary": primary, "back": (5.0, 30.0)})


@pytest.fixture
async def store():
    """Store sobre un esquema temporal: tablas propias aisladas, catálogo (public.exercise) a la vista."""
    if not os.environ.get("PGHOST"):
        pytest.skip("sin PGHOST: hace falta el Postgres de docker compose")
    import psycopg
    from psycopg_pool import AsyncConnectionPool

    from workout_coach.store import Store

    schema = f"test_{uuid.uuid4().hex[:12]}"
    async with await psycopg.AsyncConnection.connect(autocommit=True) as admin:
        await admin.execute(f'CREATE SCHEMA "{schema}"')
        try:
            async with AsyncConnectionPool(kwargs={"options": f"-c search_path={schema},public"}, open=False) as pool:
                s = Store(pool)
                await s.setup()
                yield s
        finally:
            await admin.execute(f'DROP SCHEMA "{schema}" CASCADE')
