"""Textos de la interfaz: nombres en español y datos ajenos mostrados como texto."""

import re

# Los ejercicios que reconoce pose-ml (pose_ml/exercises.py), con los mismos nombres.
EXERCISES = {"squat": "Sentadilla", "lunge": "Zancada", "pushup": "Flexión", "curl": "Curl de bíceps",
             "press": "Press de hombros"}
# Material del catálogo (columna equipment, en inglés) para elegir alternativas; fuera, el de cardio.
EQUIPMENT = {"body weight": "Peso corporal", "dumbbell": "Mancuernas", "barbell": "Barra", "ez barbell": "Barra Z",
             "kettlebell": "Kettlebell", "band": "Banda elástica", "resistance band": "Banda de resistencia",
             "cable": "Polea", "leverage machine": "Máquina guiada", "smith machine": "Máquina Smith",
             "sled machine": "Prensa", "weighted": "Lastre", "assisted": "Máquina asistida",
             "stability ball": "Fitball", "medicine ball": "Balón medicinal", "bosu ball": "Bosu", "rope": "Cuerda"}

# ":" escapado: ni directivas de Streamlit (:red[...], :material/...:) ni "\" sueltas dentro de una URL. Las URL
# sueltas se enlazan igual (Streamlit las enlaza tras el parseo, en pestaña nueva); lo que no se forma es [texto](url).
_MARKDOWN = re.compile(r"([\\`*_{}\[\]()#+\-.:!|<>~$])")


def escape(text: str) -> str:
    """Texto del catálogo o del coach dentro de Markdown: sin enlaces, imágenes, HTML ni fórmulas."""
    return _MARKDOWN.sub(r"\\\1", text)


def reps_text(reps: list[int]) -> str:
    """[2, 4, 5] → "repeticiones 2, 4 y 5"."""
    if len(reps) == 1:
        return f"repetición {reps[0]}"
    return f"repeticiones {', '.join(map(str, reps[:-1]))} y {reps[-1]}"
