"""MrTrAIner · entrenador en directo (Streamlit).

La cámara va del navegador a pose-ml por WebSocket (camera.js): esta página no toca los frames. El servidor de
Streamlit pide a workout-coach la serie y la ficha de cada ejercicio, y a MinIO los GIFs del catálogo.

Entorno: COACH_URL (http://localhost:8002), POSE_WS_URL (ws://localhost:8001/ws: lo abre el navegador), S3_BUCKET y
las variables de boto3 (AWS_ENDPOINT_URL_S3, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION).
"""

import os
from statistics import mean

import streamlit as st

from frontend_app import charts, clients
from frontend_app.camera import camera
from frontend_app.coach import SESSION_ID, CoachError
from frontend_app.evidence import DAYS, parse
from frontend_app.media import MediaError
from frontend_app.series import fatigue_at, faults
from frontend_app.text import EQUIPMENT, EXERCISES, escape, reps_text

POSE_WS_URL = os.environ.get("POSE_WS_URL", "ws://localhost:8001/ws")


@st.cache_data(ttl=3600, show_spinner=False)
def reference(name: str) -> dict:
    return clients.coach().exercise(name)


@st.cache_data(ttl=3600, show_spinner=False)
def alternatives(exercise_id: str, equipment: tuple[str, ...]) -> list[dict]:
    return clients.coach().substitutes(exercise_id, list(equipment), limit=3)


@st.cache_data(max_entries=64, show_spinner=False)
def gif(key: str) -> bytes:
    return clients.media().gif(key)


def card(exercise: dict) -> None:
    """El GIF del catálogo a su tamaño (180 px: la licencia no deja ampliarlo) con su atribución, y los pasos."""
    media, steps = st.columns([1, 2], gap="medium")
    with media:
        try:
            st.image(gif(exercise["gif_key"]), width=180)
        except MediaError:
            st.caption("GIF no disponible: MinIO no responde")
        st.caption(escape(exercise["attribution"]))
    with steps:
        st.markdown("\n".join(f"{i}. {escape(step)}" for i, step in enumerate(exercise["steps_es"] or [], start=1)))


def pick(detected: str | None) -> str:
    """El ejercicio que detecta la cámara; el usuario puede elegir otro hasta que la cámara detecte uno nuevo."""
    if detected:
        st.session_state["followed"] = detected
    followed = st.session_state.get("followed", "squat")
    # Una clave por ejercicio detectado: al cambiar, el selector vuelve a empezar en él; entre medias manda el usuario.
    return st.segmented_control("Ejercicio", list(EXERCISES), format_func=EXERCISES.get, default=followed,
                                required=True, key=f"exercise-{followed}", label_visibility="collapsed")


def guide(name: str) -> None:
    """Cómo se hace el ejercicio y alternativas con el material disponible."""
    try:
        ref = reference(name)
    except CoachError as e:
        st.info(f"{e}: sin la ficha del ejercicio por ahora", icon=":material/cloud_off:")
        return
    st.subheader("Cómo se hace", anchor=False)
    st.caption(f"Del catálogo: {escape(ref['name'])} · {EQUIPMENT.get(ref['equipment'], escape(ref['equipment']))}")
    card(ref)

    st.subheader("Alternativas", anchor=False)
    equipment = st.multiselect("Con tu material", list(EQUIPMENT), default=["body weight", "dumbbell"],
                               format_func=EQUIPMENT.get, key="equipment", placeholder="Cualquier material")
    try:
        found = alternatives(ref["id"], tuple(equipment))
    except CoachError as e:
        st.info(f"{e}: sin alternativas por ahora", icon=":material/cloud_off:")
        return
    if not found:
        st.caption("Ninguna para ese material")
    for s in found:
        with st.expander(f"{escape(s['name'])} · {EQUIPMENT.get(s['equipment'], escape(s['equipment']))}"):
            card(s)


def workout(session_id: str | None, live: bool) -> None:
    """La serie en curso: se refresca cada 2 s mientras la cámara está en directo."""

    @st.fragment(run_every="2s" if live else None)
    def panel() -> None:
        if not session_id:
            st.caption("Pulsa Empezar: aquí verás cada repetición, su recorrido, su ritmo y los errores de técnica")
            return
        try:
            data = clients.coach().session(session_id)
        except CoachError as e:
            st.info(f"{e}. La cámara sigue contando: la serie vuelve aquí cuando responda", icon=":material/cloud_off:")
            return
        if data is None:
            st.caption("Haz la primera repetición: aquí verás su recorrido y su ritmo")
            return
        current = data["sets"][-1]
        st.subheader(f"{current['label']} · serie {current['set_no']}", anchor=False)
        count, valid, pace = st.columns(3)
        count.metric("Repeticiones", current["count"])
        valid.metric("Con buena técnica", current["valid"])
        pace.metric("Duración media", f"{mean(r['duration_s'] for r in current['reps']):.1f} s".replace(".", ","))
        plot, notes = st.columns([3, 2], gap="large")
        with plot:
            moves, tempo = charts.set_charts(current)
            st.altair_chart(moves, width="stretch")
            st.altair_chart(tempo, width="stretch")
            st.caption("Cada columna va del ángulo mínimo al máximo de la articulación que cuenta. Banda gris: las 3 "
                       "primeras repeticiones. Zona ámbar: fatiga")
        with notes:
            if current["fatigue"]:
                st.warning("  \n".join([f"**Fatiga desde la repetición {fatigue_at(current)}**",
                                        *map(escape, current["fatigue"]), "Descansa antes de la siguiente serie"]),
                           icon=":material/battery_alert:")
            found = faults(current)
            st.markdown("**Errores de técnica**")
            if not found:
                st.caption("Ninguno en esta serie")
            for fault, reps in found:
                st.markdown(f"{escape(fault)}  \n:gray[{reps_text(reps)}]")
            photos = st.session_state.get("photos", {})
            keys = [(i, (session_id, current["exercise"], r["n"])) for i, r in enumerate(current["reps"], start=1)]
            shots = [(i, photos[key]) for i, key in keys if key in photos]
            for i, photo in shots[-3:]:  # las últimas: el resto sigue en MinIO hasta que las borres
                st.image(photo, caption=f"Repetición {i}")
            if len(data["sets"]) > 1:
                st.markdown("**Series de esta sesión**")
                st.dataframe([{"Ejercicio": s["label"], "Serie": s["set_no"], "Reps": s["count"],
                               "Correctas": s["valid"], "Fatiga desde": fatigue_at(s)} for s in data["sets"]],
                             hide_index=True, width="stretch")

    panel()


def evidence(cam, session_id: str | None) -> None:
    """Fotos de las repeticiones con errores: solo con el interruptor encendido y solo de la sesión de la cámara.
    Se guardan en MinIO y se enseñan desde la memoria de esta pestaña: {(session_id, exercise, n): jpeg}."""
    consent = st.toggle("Guardar una foto de cada repetición con errores", key="evidence",
                        help=f"Una tira de 4 fotos con tu esqueleto, en un bucket privado del MinIO de este equipo. "
                             f"Se borran solas a los {DAYS} días")
    if consent and cam.evidence and session_id:
        try:
            shot = parse(cam.evidence)
            if shot[0] == session_id:
                clients.evidence().save(*shot)
                st.session_state.setdefault("photos", {})[shot[:3]] = shot[3]
        except ValueError:
            pass  # no tiene forma de foto de esta cámara: se descarta
        except MediaError as e:
            st.toast(f"{e}. La foto no se ha guardado", icon=":material/cloud_off:")
    # Cada Empezar es una sesión nueva de pose-ml: se borran las fotos de todas las de esta pestaña.
    if (photos := st.session_state.get("photos")) and st.button("Borrar mis fotos", icon=":material/delete:",
                                                                type="tertiary"):
        try:
            for sid in {key[0] for key in photos}:
                clients.evidence().delete(sid)
            st.session_state["photos"] = {}
            st.rerun()  # sin el botón ni las fotos
        except MediaError as e:
            st.toast(f"{e}. Vuelve a probar", icon=":material/cloud_off:")


st.set_page_config(page_title="MrTrAIner · entrenador en directo", page_icon=":material/fitness_center:",
                   layout="wide")
st.title("MrTrAIner", anchor=False)
st.caption("Cuenta tus repeticiones y corrige la técnica midiendo los ángulos de tus articulaciones con la webcam")

picker = st.container()  # el selector va encima de todo, pero se decide después de la cámara: sigue lo que detecta
live, info = st.columns([3, 2], gap="large")
with live:  # la cámara, siempre la primera de su columna: si cambiara de sitio, Streamlit la volvería a montar
    cam = camera(POSE_WS_URL, evidence=st.session_state.get("evidence", False))
    # Lo que manda la cámara viene del navegador: solo pasa lo que tiene forma de id de sesión o de ejercicio.
    session_id = cam.session_id if isinstance(cam.session_id, str) and SESSION_ID.fullmatch(cam.session_id) else None
    evidence(cam, session_id)
with picker:
    name = pick(cam.exercise if isinstance(cam.exercise, str) and cam.exercise in EXERCISES else None)
with info:
    guide(name)

st.divider()
workout(session_id, live=bool(cam.live))
