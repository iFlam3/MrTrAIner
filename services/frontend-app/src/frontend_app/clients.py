"""Un cliente de workout-coach y dos de MinIO (GIFs y fotos) por proceso, compartidos por todas las sesiones.
La página los pide aquí en cada uso, así los tests los cambian por otros de mentira."""

import os

import streamlit as st

from frontend_app.coach import Coach
from frontend_app.evidence import Evidence
from frontend_app.media import Media


@st.cache_resource
def coach() -> Coach:
    return Coach(os.environ.get("COACH_URL", "http://localhost:8002"))


@st.cache_resource
def media() -> Media:
    return Media()


@st.cache_resource
def evidence() -> Evidence:
    return Evidence()
