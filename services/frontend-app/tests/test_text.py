import re

from frontend_app.text import EXERCISES, escape, reps_text


def test_catalog_text_cannot_become_a_link_an_image_or_html():
    out = escape("Mira ![x](http://evil/p.png), [aquí](http://evil), <img src=x> y $x$")
    assert re.search(r"(?<!\\)[\[\]()<>!$]", out) is None  # todo lo que forma enlaces, imágenes o HTML, escapado


def test_streamlit_directives_cannot_form():
    out = escape("Mira :red[esto] y :material/warning: en https://gymvisual.com/")
    assert re.search(r"(?<!\\):", out) is None  # ni colores, ni iconos; la URL, sin "\" suelta dentro del enlace


def test_plain_text_keeps_its_characters():
    text = "Baja más: 90° (paralela) - 3.5 s #1"
    assert escape(text).replace("\\", "") == text


def test_reps_are_listed_in_spanish():
    assert reps_text([3]) == "repetición 3"
    assert reps_text([1, 2]) == "repeticiones 1 y 2"
    assert reps_text([2, 4, 5]) == "repeticiones 2, 4 y 5"


def test_exercises_are_the_five_of_pose_ml():
    assert list(EXERCISES) == ["squat", "lunge", "pushup", "curl", "press"]
