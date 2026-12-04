"""Postgres: la serie temporal de repeticiones (dueño: este servicio) y el catálogo (dueño: etl-catalog-service)."""

from datetime import timedelta
from importlib.resources import files

from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from workout_coach.consumer import RepEvent
from workout_coach.fatigue import Rep, fatigue, set_number

SCHEMA = files("workout_coach").joinpath("schema.sql").read_text(encoding="utf-8")

# Patrón de movimiento según el nombre del ejercicio (en inglés en el catálogo): gana el primero que encaja. Las
# claves son los ejercicios de pose-ml. Es la señal que le falta al embedding al cambiar de material (Fase 2: con
# peso corporal, los fondos salían antes que el push-up como sustituto del press de banca).
# Regex de Postgres: \m y \M son inicio y fin de palabra ("cable squatting curl" es un curl, no una sentadilla).
MOVEMENTS = {
    "lunge": r"lunge|split squat|step.?up",
    "squat": r"\msquats?\M|leg press",
    "pushup": r"push.?up|bench press|chest press|floor press",  # empuje horizontal
    "press": r"press",                                         # empuje vertical: el resto de los press
    "curl": r"curl",
}
# Músculos objetivo de cada ejercicio de pose-ml: columna target del catálogo (19 valores, sin sinónimos).
TARGETS = {"squat": ["glutes", "quads"], "lunge": ["glutes", "quads"], "pushup": ["pectorals"],
           "press": ["delts"], "curl": ["biceps"]}
# Ejercicio del catálogo que enseña el frontend (GIF y pasos) para cada uno de pose-ml. Elegidos a mano: el más
# cercano al centroide salía raro (sentadilla Zercher, flexión inclinada con agarre invertido). GIF de perfil
# cuando lo hay (la cámara mira de lado) y material de casa: mancuernas o nada.
REFERENCES = {"squat": "0413", "lunge": "0336", "pushup": "0662", "curl": "0294", "press": "0426"}

MOVEMENT = sql.SQL("CASE {} END").format(sql.SQL(" ").join(
    sql.SQL("WHEN name ~* {} THEN {}").format(sql.Literal(rx), sql.Literal(m)) for m, rx in MOVEMENTS.items()))
ANCHOR = sql.SQL("SELECT id, name, ARRAY[target] AS targets, {} AS movement FROM exercise WHERE id = %s").format(MOVEMENT)
EXERCISE = sql.SQL("SELECT id, name, target, equipment, {} AS movement, instruction_steps -> 'es' AS steps_es, gif_key,"
                   " attribution FROM exercise WHERE id = %s").format(MOVEMENT)
SUBSTITUTES = sql.SQL("""
WITH catalog AS (SELECT *, {movement} AS movement FROM exercise),
anchor AS (  -- ejercicio del catálogo: su embedding; de pose-ml: el centroide de los de su patrón y músculo
    SELECT coalesce((SELECT embedding FROM exercise WHERE id = %(id)s),
                    (SELECT avg(embedding) FROM catalog WHERE movement = %(movement)s AND target = ANY(%(targets)s)))
           AS embedding
)
SELECT c.id, c.name, c.target, c.equipment, (c.movement = %(movement)s) IS TRUE AS same_movement,
       round((c.embedding <=> a.embedding)::numeric, 3)::float8 AS distance,
       c.instruction_steps -> 'es' AS steps_es, c.gif_key, c.attribution
FROM catalog c, anchor a
WHERE c.target = ANY(%(targets)s) AND c.id IS DISTINCT FROM %(id)s
  AND (%(equipment)s::text[] IS NULL OR c.equipment = ANY(%(equipment)s::text[]))
ORDER BY same_movement DESC, c.embedding <=> a.embedding, c.id
LIMIT %(limit)s
""").format(movement=MOVEMENT)


class Store:
    def __init__(self, pool: AsyncConnectionPool):
        self.pool = pool

    async def setup(self) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(SCHEMA)

    async def ping(self) -> None:
        """Falla en 2 s si Postgres no responde: /health contesta antes que el timeout del healthcheck (3 s)."""
        async with self.pool.connection(timeout=2) as conn:
            await conn.execute("SELECT 1")

    async def record(self, e: RepEvent) -> None:
        """Guarda la repetición con su serie y su veredicto de fatiga. Idempotente: Redis puede reentregarla."""
        key = [e.session_id, e.exercise, e.n]
        async with self.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("SELECT set_no, ts FROM rep WHERE session_id = %s AND exercise = %s AND n < %s"
                              " ORDER BY n DESC LIMIT 1", key)
            prev = await cur.fetchone()
            set_no = set_number(prev and (prev["set_no"], prev["ts"]), e.ts - timedelta(seconds=e.duration_s))
            await cur.execute("SELECT rom, duration_s, valid FROM rep WHERE session_id = %s AND exercise = %s AND n < %s"
                              " AND set_no = %s ORDER BY n", key + [set_no])
            reps = [Rep(**r) for r in await cur.fetchall()] + [Rep(e.rom, e.duration_s, e.valid)]
            await cur.execute(
                "INSERT INTO rep (session_id, exercise, n, set_no, ts, label, duration_s, valid, faults, rom, stats,"
                " fatigue) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                key + [set_no, e.ts, e.label, e.duration_s, e.valid, e.faults, e.rom, Jsonb(e.stats), fatigue(reps)])

    async def sessions(self, limit: int) -> list[dict]:
        """Últimas sesiones con repeticiones, la más reciente primero."""
        return await self._all(
            "SELECT session_id, min(ts) AS first_rep_at, max(ts) AS last_rep_at, count(*) AS reps,"
            " count(*) FILTER (WHERE valid) AS valid, array_agg(DISTINCT exercise ORDER BY exercise) AS exercises,"
            " bool_or(fatigue <> '{}') AS fatigue FROM rep GROUP BY session_id ORDER BY last_rep_at DESC LIMIT %s",
            [limit])

    async def session(self, session_id: str) -> dict | None:
        """Series de la sesión en orden, cada una con sus repeticiones: lo que dibuja el frontend."""
        rows = await self._all(
            "SELECT exercise, label, set_no, n, ts, duration_s, valid, faults, rom, stats -> 'primary' AS primary,"
            " fatigue FROM rep WHERE session_id = %s ORDER BY ts, n", [session_id])
        if not rows:
            return None
        sets: dict[tuple[str, int], dict] = {}
        for r in rows:
            exercise, label, set_no = r.pop("exercise"), r.pop("label"), r.pop("set_no")
            s = sets.setdefault((exercise, set_no), {"exercise": exercise, "label": label, "set_no": set_no, "reps": []})
            s["reps"].append(r)
        for s in sets.values():
            reps = s.pop("reps")
            s |= {"count": len(reps), "valid": sum(r["valid"] for r in reps),
                  "fatigue_from": next((r["n"] for r in reps if r["fatigue"]), None),
                  "fatigue": next((r["fatigue"] for r in reversed(reps) if r["fatigue"]), []), "reps": reps}
        return {"session_id": session_id, "sets": list(sets.values())}

    async def exercise(self, exercise: str) -> dict | None:
        """Ficha de un ejercicio del catálogo ("0413") o la de referencia de uno de pose-ml ("squat"): nombre,
        material, pasos en español, GIF y atribución. None si no existe."""
        found = await self._all(EXERCISE, [REFERENCES.get(exercise, exercise)])
        return found[0] if found else None

    async def substitutes(self, exercise: str, equipment: list[str] | None, limit: int) -> dict | None:
        """Sustitutos de un ejercicio de pose-ml ("squat") o del catálogo ("0025"). Filtra por músculo objetivo y
        material; ordena primero los del mismo patrón de movimiento y, dentro, los más cercanos por embedding.
        None si el ejercicio no existe."""
        if exercise in TARGETS:
            anchor = {"id": None, "targets": TARGETS[exercise], "movement": exercise}
        elif not (found := await self._all(ANCHOR, [exercise])):
            return None
        else:
            anchor = found[0]
        rows = await self._all(SUBSTITUTES, {"id": anchor["id"], "targets": anchor["targets"],
                                             "movement": anchor["movement"], "equipment": equipment, "limit": limit})
        return {"exercise": exercise, "targets": anchor["targets"], "movement": anchor["movement"], "substitutes": rows}

    async def _all(self, query, params=None) -> list[dict]:
        async with self.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, params)
            return await cur.fetchall()
