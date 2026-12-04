"""Consumidor de las repeticiones que publica pose-ml en Redis Streams."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Annotated

import redis.asyncio as redis
from pydantic import AwareDatetime, BaseModel, Field, ValidationError, model_validator

log = logging.getLogger(__name__)


class RepEvent(BaseModel):
    """Repetición completada, tal como la publica pose-ml (ver pose_ml/app.py).

    Se valida entera: un mensaje roto se descarta en vez de atascar el stream o colarse en la base de datos.
    """

    session_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    ts: AwareDatetime  # fin de la repetición
    exercise: Annotated[str, Field(pattern=r"^[a-z_]{1,32}$")]
    label: Annotated[str, Field(max_length=64)]
    n: Annotated[int, Field(ge=1)]
    valid: bool
    faults: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=20)]
    duration_s: Annotated[float, Field(gt=0, le=60)]
    stats: dict[str, tuple[float, float]]  # [mín, máx] de cada ángulo durante la repetición

    @model_validator(mode="after")
    def _primary_moves(self):
        lo, hi = self.stats.get("primary", (0.0, 0.0))
        if not hi > lo:
            raise ValueError("stats.primary tiene que ser [mín, máx] con recorrido")
        return self

    @property
    def rom(self) -> float:
        """Grados que recorre el ángulo principal."""
        lo, hi = self.stats["primary"]
        return round(hi - lo, 1)


class Consumer:
    """Grupo de consumidores sobre el stream: cada repetición se procesa al menos una vez.

    El ack va después de procesar. Si el servicio cae antes, el mensaje queda pendiente y este consumidor lo vuelve a
    leer al arrancar (por eso guardar es idempotente). Ante un error transitorio (Postgres caído) no hay ack: se
    reintenta con espera creciente. Un mensaje inválido o que falla por otra causa se descarta con un aviso en el
    log (sigue en el stream para inspeccionarlo): no puede bloquear a los que vienen detrás.
    Una réplica: con varias, cada una necesita su nombre y reclamar (XAUTOCLAIM) los pendientes de las caídas.
    """

    def __init__(self, client: redis.Redis, handle: Callable[[RepEvent], Awaitable[None]], *, stream: str,
                 group: str, name: str, transient: tuple[type[BaseException], ...] = (OSError,), count: int = 100,
                 block_ms: int = 5000, retry_s: float = 1.0):
        self.client, self.handle, self.stream, self.group, self.name = client, handle, stream, group, name
        self.transient, self.count, self.block_ms, self.retry_s = transient, count, block_ms, retry_s
        self._backlog = True  # al arrancar, primero lo entregado a este consumidor y sin ack
        self.error: str | None = None  # el último fallo mientras no se recupera: lo muestra /health

    async def setup(self) -> None:
        """Crea el grupo (y el stream) si no existen. Un grupo nuevo empieza por el principio del stream."""
        try:
            await self.client.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except redis.ResponseError as e:
            if "BUSYGROUP" not in str(e):
                raise

    async def step(self) -> int:
        """Lee un lote (pendientes propios primero, luego nuevos, esperando hasta block_ms) y lo procesa."""
        start, block = ("0", None) if self._backlog else (">", self.block_ms)
        reply = await self.client.xreadgroup(self.group, self.name, {self.stream: start}, count=self.count, block=block)
        messages = reply[0][1] if reply else []
        if self._backlog and not messages:
            self._backlog = False
        for msg_id, fields in messages:
            await self._process(msg_id, fields)
        return len(messages)

    async def run(self) -> None:
        """Bucle del servicio: no termina hasta que lo cancelan; ante errores espera y reintenta."""
        delay = self.retry_s
        while True:
            try:
                await self.setup()
                while True:
                    await self.step()
                    delay, self.error = self.retry_s, None
            except Exception as e:  # CancelledError no es Exception: cancelar sí lo para
                self.error = f"no puedo procesar el stream de Redis {self.stream}: {e}"
                log.warning("%s. Reintento en %.1f s", self.error, delay)
                self._backlog = True
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)

    async def _process(self, msg_id: str, fields: dict | None) -> None:
        try:
            event = RepEvent.model_validate_json(fields["data"])
        except (KeyError, TypeError, ValidationError) as e:  # TypeError: entrada recortada del stream (sin campos)
            log.warning("descarto el mensaje %s de %s: no es una repetición válida (%s)", msg_id, self.stream, e)
        else:
            try:
                await self.handle(event)
            except self.transient:
                raise
            except Exception:
                log.exception("descarto el mensaje %s de %s: falló al procesarlo", msg_id, self.stream)
        await self.client.xack(self.stream, self.group, msg_id)
