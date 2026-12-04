"""Componente de cámara en directo (st.components.v2: corre en la página, sin iframe, así getUserMedia y el
WebSocket a pose-ml funcionan con el origen de la app). El JS y el CSS van en camera.js y camera.css."""

from importlib.resources import files

import streamlit as st

_assets = files("frontend_app")
_camera = st.components.v2.component(
    "mrtrainer.camera",
    css=_assets.joinpath("camera.css").read_text(encoding="utf-8"),
    js=_assets.joinpath("camera.js").read_text(encoding="utf-8"),
)


def _ignore() -> None:
    """Los valores se leen del resultado; el callback solo los registra (sin él no aparecen)."""


def camera(ws_url: str, *, evidence: bool, key: str = "camera"):
    """Monta la cámara. El resultado trae session_id (sesión de pose-ml), exercise (último ejercicio detectado),
    live y, solo en la ejecución que la dispara, evidence: {session_id, exercise, n, jpeg en base64}.

    data cambia solo con la configuración: si cambiara en cada ejecución, Streamlit volvería a llamar al JS."""
    return _camera(key=key, data={"ws_url": ws_url, "evidence": evidence}, on_session_id_change=_ignore,
                   on_exercise_change=_ignore, on_live_change=_ignore, on_evidence_change=_ignore)
