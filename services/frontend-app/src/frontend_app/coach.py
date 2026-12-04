"""Cliente de la API de workout-coach. Lo llama el servidor de Streamlit (en compose, http://workout-coach:8000),
nunca el navegador: la API no tiene CORS."""

import re
from urllib.parse import quote

import requests

SESSION_ID = re.compile(r"[0-9a-f]{32}")  # la sesión llega del navegador (componente de cámara): se valida aquí
EXERCISE = re.compile(r"[a-z]{1,16}|\d{4}")  # ejercicio de pose-ml ("squat") o id del catálogo ("0413")


class CoachError(Exception):
    """workout-coach no responde o contesta con un error: la interfaz lo dice y sigue funcionando."""


class Coach:
    def __init__(self, url: str, timeout: float = 3.0):
        self.url, self.timeout = url.rstrip("/"), timeout

    def session(self, session_id: str) -> dict | None:
        """Series de la sesión con cada repetición. None si todavía no hay ninguna guardada."""
        if not SESSION_ID.fullmatch(session_id):
            raise ValueError(f"id de sesión no válido: {session_id!r}")
        return self._get(f"/sessions/{session_id}", missing_ok=True)

    def exercise(self, exercise: str) -> dict:
        """Ficha para enseñar el ejercicio: nombre, material, pasos en español, GIF y atribución."""
        if not EXERCISE.fullmatch(exercise):
            raise ValueError(f"ejercicio no válido: {exercise!r}")
        return self._get(f"/exercises/{quote(exercise, safe='')}")

    def substitutes(self, exercise: str, equipment: list[str], limit: int = 3) -> list[dict]:
        """Ejercicios del catálogo para los mismos músculos con el material indicado, el mismo movimiento primero."""
        found = self._get("/substitutes", {"exercise": exercise, "equipment": equipment, "limit": limit})
        return found["substitutes"]

    def _get(self, path: str, params: dict | None = None, missing_ok: bool = False):
        try:
            r = requests.get(self.url + path, params=params, timeout=self.timeout)
        except requests.RequestException as e:
            raise CoachError(f"workout-coach no responde: {e}") from None
        if r.status_code == 404 and missing_ok:
            return None
        if r.status_code != 200:
            raise CoachError(f"workout-coach contestó {r.status_code} en {path}")
        return r.json()
