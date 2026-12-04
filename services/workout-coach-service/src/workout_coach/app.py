"""workout-coach: consume las repeticiones de pose-ml, detecta la fatiga, guarda la serie temporal y sugiere sustitutos.

API (JSON, documentada en /docs):
  GET /health                  200 si Postgres responde y el consumidor de Redis funciona; si no, 503 con el motivo.
  GET /sessions?limit=20       últimas sesiones con repeticiones, la más reciente primero.
  GET /sessions/{session_id}   series de la sesión (ejercicio, repeticiones, válidas, fatiga) con cada repetición:
                               lo que dibuja el frontend.
  GET /exercises/squat         ficha del catálogo para enseñar el ejercicio (pasos en español, GIF, atribución): la de
                               referencia de un ejercicio de pose-ml o la de un id del catálogo ("0413").
  GET /substitutes?exercise=squat&equipment=dumbbell&equipment=body%20weight&limit=5
                               sustitutos del catálogo para un ejercicio de pose-ml (squat, lunge, pushup, curl, press)
                               o un id del catálogo ("0025"): mismo músculo objetivo y el material pedido.

En segundo plano, un grupo de consumidores lee el stream REPS_STREAM (por defecto mrtrainer:reps) y guarda cada
repetición en Postgres con su serie y su veredicto de fatiga.

Seguridad: Host en lista blanca (DNS rebinding: una web abierta en el navegador no puede leer la API a través de
localhost), parámetros validados, SQL parametrizado y sin CORS (el frontend la llama desde su servidor).
"""

import asyncio
import logging
import os
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from typing import Annotated

import psycopg
import redis.asyncio as redis
from fastapi import FastAPI, HTTPException, Path, Query
from fastapi.responses import JSONResponse
from psycopg_pool import AsyncConnectionPool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from workout_coach.consumer import Consumer
from workout_coach.store import TARGETS, Store

log = logging.getLogger(__name__)


def create_app(*, store=None, consumer=None, allowed_hosts: list[str] | None = None) -> FastAPI:
    """Sin argumentos, todo sale del entorno: PG* (libpq), REDIS_URL, REDIS_PASSWORD, REPS_STREAM, CONSUMER_NAME y
    ALLOWED_HOSTS. Los tests inyectan store y consumer."""
    hosts = allowed_hosts or os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1,workout-coach").split(",")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal store, consumer
        async with AsyncExitStack() as stack:
            if store is None:
                # Conexión: variables PG* de libpq. timeout: sin Postgres, cada petición falla (503) en 5 s, no en 30.
                pool = AsyncConnectionPool(min_size=1, max_size=4, timeout=5, open=False)
                await pool.open(wait=True, timeout=15)  # sin Postgres no arranca: fallo visible, no a medias
                stack.push_async_callback(pool.close)
                store = Store(pool)
                await store.setup()
            if consumer is None:
                # Contraseña aparte de la URL (con @, / o : la rompería). socket_timeout > BLOCK de XREADGROUP (5 s).
                client = redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
                                        password=os.environ.get("REDIS_PASSWORD"), decode_responses=True,
                                        socket_connect_timeout=2, socket_timeout=10)
                stack.push_async_callback(client.aclose)
                consumer = Consumer(client, store.record, stream=os.environ.get("REPS_STREAM", "mrtrainer:reps"),
                                    group="workout-coach", name=os.environ.get("CONSUMER_NAME", "coach-1"),
                                    transient=(OSError, psycopg.OperationalError))
            task = asyncio.create_task(consumer.run())
            app.state.consumer_task = task
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="MrTrAIner · workout-coach", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.exception_handler(psycopg.OperationalError)  # incluye PoolTimeout: Postgres caído o reiniciando
    async def database_down(request, exc):
        log.warning("%s %s: Postgres no responde: %s", request.method, request.url.path, exc)
        return JSONResponse({"detail": "Postgres no responde: prueba en unos segundos"}, status_code=503)

    @app.get("/health")
    async def health():
        try:
            await store.ping()
        except Exception as e:
            log.warning("health: Postgres no responde: %s", e)
            raise HTTPException(503, "Postgres no responde") from None
        if app.state.consumer_task.done():
            raise HTTPException(503, "El consumidor de Redis se ha parado")
        if consumer.error:
            raise HTTPException(503, "El consumidor de Redis está fallando: reintenta solo, mira el log")
        return {"status": "ok"}

    @app.get("/sessions")
    async def sessions(limit: Annotated[int, Query(ge=1, le=100)] = 20):
        return await store.sessions(limit)

    @app.get("/sessions/{session_id}")
    async def session(session_id: Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]):
        if (found := await store.session(session_id)) is None:
            raise HTTPException(404, "No hay repeticiones de esa sesión")
        return found

    @app.get("/exercises/{exercise}")
    async def exercise(exercise: Annotated[str, Path(pattern=r"^([a-z]{1,16}|\d{4})$")]):
        if (found := await store.exercise(exercise)) is None:
            raise HTTPException(404, f"Ejercicio desconocido: usa {', '.join(TARGETS)} o un id del catálogo")
        return found

    @app.get("/substitutes")
    async def substitutes(exercise: Annotated[str, Query(pattern=r"^([a-z]{1,16}|\d{4})$")],
                          equipment: Annotated[list[Annotated[str, Query(max_length=40)]] | None,
                                               Query(max_length=30)] = None,
                          limit: Annotated[int, Query(ge=1, le=20)] = 5):
        if (found := await store.substitutes(exercise, equipment, limit)) is None:
            raise HTTPException(404, f"Ejercicio desconocido: usa {', '.join(TARGETS)} o un id del catálogo")
        return found

    return app
