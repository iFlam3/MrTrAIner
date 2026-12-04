"""Pose en tiempo real por WebSocket: un frame de cámara por mensaje, una respuesta por frame.

Protocolo de /ws (una conexión = una sesión de entrenamiento):
  servidor → {"type": "hello", "session_id": "<32 hex>", "exercises": {"squat": "Sentadilla", ...}}
             Llega con el modelo de pose ya cargado: desde ahí el cliente manda frames.
  cliente  → mensaje binario: un frame JPEG, PNG o WebP de hasta 1920×1080 y 2 MiB.
  servidor → {"type": "frame",
              "landmarks": [[x, y, visibilidad] × 33] (x, y de 0 a 1 sobre el frame) | null si no hay nadie,
              "angles": {"knee_l": 172.3, ...} en grados (faltan las articulaciones que no se ven),
              "exercise": "squat" | null (patrón de la última repetición; null hasta completar la primera),
              "reps": {"squat": 3, ...},
              "rep": {"exercise", "label", "n", "valid", "faults", "duration_s", "rom": [mín, máx]} | null
                     (repetición completada en este frame; "rom" es el rango del ángulo que cuenta),
              "ms": tiempo de proceso en el servidor}
           | {"type": "error", "detail": "..."}  (frame ilegible o mensaje de texto: la sesión sigue)
  El cliente espera cada respuesta antes de mandar el siguiente frame (stop-and-wait): si el servidor va más
  lento que la cámara se saltan frames en vez de acumular retraso.
  Cierres: 1013 servidor ocupado (tope de sesiones), 1000 sesión inactiva. Un Origin ajeno se rechaza en el
  handshake (el navegador ve un 403).

Cada repetición completada se publica en el stream de Redis REPS_STREAM como {"data": "<json>"}: session_id, ts
(UTC), la clasificación y el rango de cada ángulo durante la repetición ("stats"), para workout-coach-service.

Seguridad: Origin en lista blanca o del mismo origen (otra web abierta en el navegador no puede abrir sesiones:
CSWSH), Host en lista blanca (DNS rebinding), tope de sesiones simultáneas (cada una carga su modelo y ocupa un
hilo de CPU) y cierre por inactividad (una pestaña olvidada no retiene su plaza).
"""

import asyncio
import json
import logging
import os
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

import numpy as np
import redis.asyncio as redis
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from pose_ml.exercises import PATTERNS
from pose_ml.geometry import Pose, features
from pose_ml.session import Session

log = logging.getLogger(__name__)

DEFAULT_MODEL = "/opt/models/pose_landmarker_full.task"
STREAM_MAXLEN = 10_000  # el stream es un buffer hacia workout-coach, no el histórico


class Estimator(Protocol):
    def detect(self, frame: bytes) -> Pose | None: ...
    def close(self) -> None: ...


class Publisher(Protocol):
    async def publish(self, event: dict) -> None: ...


class RedisPublisher:
    """Si Redis falla, la repetición se pierde con un aviso en el log: el bus no corta el entrenamiento."""

    def __init__(self, url: str, stream: str, password: str | None = None):
        # Contraseña aparte de la URL: con @, / o : dentro rompería la URL. Si la URL trae una, manda la de la URL.
        self._redis = redis.from_url(url, password=password, socket_connect_timeout=1, socket_timeout=2)
        self._stream = stream

    async def publish(self, event: dict) -> None:
        try:
            await self._redis.xadd(self._stream, {"data": json.dumps(event, ensure_ascii=False)},
                                   maxlen=STREAM_MAXLEN, approximate=True)
        except redis.RedisError as e:
            log.warning("repetición no publicada en %s: %s", self._stream, e)

    async def close(self) -> None:
        await self._redis.aclose()


def create_app(*, estimator_factory: Callable[[], Estimator] | None = None, publisher: Publisher | None = None,
               allowed_origins: list[str] | None = None, allowed_hosts: list[str] | None = None,
               max_sessions: int | None = None, idle_seconds: float | None = None,
               clock: Callable[[], float] = time.monotonic) -> FastAPI:
    """Lo que no llega por argumento (tests) sale de las variables de entorno (contenedor)."""
    if estimator_factory is None:
        estimator_factory = _pose_estimator(os.environ.get("POSE_MODEL", DEFAULT_MODEL))
    if publisher is None and (url := os.environ.get("REDIS_URL")):
        publisher = RedisPublisher(url, os.environ.get("REPS_STREAM", "mrtrainer:reps"),
                                   password=os.environ.get("REDIS_PASSWORD") or None)
    origins = set(allowed_origins or _env_list("ALLOWED_ORIGINS", "http://localhost:8501,http://127.0.0.1:8501"))
    hosts = allowed_hosts or _env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
    limit = max_sessions or int(os.environ.get("MAX_SESSIONS", "2"))
    idle = idle_seconds or float(os.environ.get("IDLE_SECONDS", "30"))
    page = files("pose_ml").joinpath("static", "index.html").read_text(encoding="utf-8")
    exercises = {p.name: p.label for p in PATTERNS}
    publishing: set[asyncio.Task] = set()  # referencias vivas: asyncio solo guarda referencias débiles a las tareas
    active = 0

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        if publishing:
            await asyncio.wait(publishing)
        if isinstance(publisher, RedisPublisher):
            await publisher.close()

    app = FastAPI(title="pose-ml", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/")
    def index() -> HTMLResponse:
        return HTMLResponse(page)

    @app.websocket("/ws")
    async def live(ws: WebSocket) -> None:
        nonlocal active
        origin = ws.headers.get("origin")
        # Sin Origin no es un navegador (los navegadores siempre lo mandan) y CSWSH solo se lanza desde uno.
        if origin and origin not in origins and urlsplit(origin).netloc != ws.headers.get("host"):
            log.warning("WebSocket rechazado: Origin %s", origin)
            await ws.close(code=1008)
            return
        await ws.accept()
        if active >= limit:
            log.warning("WebSocket rechazado: %d sesiones abiertas", active)
            await ws.close(code=1013, reason=f"Servidor ocupado: ya hay {limit} sesiones abiertas. Prueba más tarde")
            return
        active += 1
        try:
            await session(ws)
        except Exception:
            log.exception("error en una sesión")
            with suppress(Exception):  # si el socket ya no existe, no hay a quién avisar
                await ws.close(code=1011, reason="Error interno del servicio de pose: prueba otra vez")
        finally:
            active -= 1

    async def session(ws: WebSocket) -> None:
        session_id, workout, frames, estimator = uuid.uuid4().hex, Session(), 0, None
        loop = asyncio.get_running_loop()
        # Un hilo por sesión: MediaPipe siempre desde el mismo hilo y, al cerrar, se puede esperar al frame en curso.
        worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"pose-{session_id[:8]}")

        def publish(event: dict) -> None:  # en segundo plano: un Redis lento no congela la respuesta en directo
            task = asyncio.create_task(publisher.publish(event))
            publishing.add(task)
            task.add_done_callback(publishing.discard)

        async def process(frame: bytes) -> dict:
            started = time.perf_counter()
            try:
                pose = await loop.run_in_executor(worker, estimator.detect, frame)
            except ValueError as e:
                return {"type": "error", "detail": str(e)}
            landmarks, angles, rep = None, {}, None
            if pose is not None:
                f = features(pose)
                landmarks = np.column_stack([pose.image, pose.visibility]).round(3).tolist()
                angles = {k: round(v, 1) for k, v in f.items()}
                for done in workout.update(f, clock()):  # en la práctica una: las posturas de los patrones se excluyen
                    if publisher:
                        publish({"session_id": session_id, "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
                                 **done})
                    rep = {k: v for k, v in done.items() if k != "stats"} | {"rom": done["stats"]["primary"]}
            return {"type": "frame", "landmarks": landmarks, "angles": angles, "exercise": workout.exercise,
                    "reps": workout.counts, "rep": rep, "ms": round((time.perf_counter() - started) * 1000, 1)}

        try:
            estimator = await loop.run_in_executor(worker, estimator_factory)  # cargar el modelo tarda
            await ws.send_json({"type": "hello", "session_id": session_id, "exercises": exercises})
            while True:
                try:
                    async with asyncio.timeout(idle):
                        message = await ws.receive()
                except TimeoutError:
                    await ws.close(code=1000, reason="Sesión cerrada por inactividad")
                    break
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("bytes") is None:
                    await ws.send_json({"type": "error",
                                        "detail": "Manda cada frame como mensaje binario: JPEG, PNG o WebP"})
                    continue
                frames += 1
                await ws.send_json(await process(message["bytes"]))
        except WebSocketDisconnect:
            pass
        finally:
            worker.shutdown(wait=True)  # si se canceló a mitad de un frame: no cerrar MediaPipe mientras infiere
            if estimator is not None:
                estimator.close()
            log.info("sesión %s cerrada: %d frames, repeticiones %s", session_id, frames, workout.counts or "ninguna")

    return app


def _pose_estimator(model: str) -> Callable[[], Estimator]:
    if not Path(model).is_file():
        raise RuntimeError(f"no está el modelo de pose en {model} (variable POSE_MODEL)")
    from pose_ml.pose import PoseEstimator  # carga MediaPipe: solo cuando se sirve de verdad

    # Cargarlo una vez al arrancar: un modelo roto o una librería nativa que falte (libEGL en una imagen slim)
    # tumban el servicio en el momento, en vez de cada sesión.
    PoseEstimator(model).close()
    return lambda: PoseEstimator(model)


def _env_list(name: str, default: str) -> list[str]:
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]
