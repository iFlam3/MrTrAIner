"""Gráficas de la serie (Altair), una sobre otra con el mismo eje de repeticiones:

- recorrido: una columna por repetición, del ángulo mínimo al máximo de la articulación que cuenta, sobre la banda
  de las 3 primeras (la referencia de la fatiga). Si la serie pierde recorrido, las columnas se encogen.
- duración: cuánto tardó cada repetición. Si la serie se frena, las barras crecen.

Gris = técnica correcta; rojo = con errores (leyenda, tooltip y lista de errores: el color nunca va solo). La zona
ámbar marca la fatiga desde la repetición en que la detectó workout-coach. Colores validados contra la superficie
oscura con el validador de la skill dataviz (gris/rojo: ΔE 8,2 con daltonismo).
"""

import math

import altair as alt

from frontend_app.series import baseline, fatigue_at, rows

COLORS = {"valid": "#6e6e75", "fault": "#dc3c3d", "fatigue": "#fbb315", "band": "#ededed"}
INK = {"secondary": "#a1a1a6", "muted": "#85858b", "grid": "#2a2a2c"}
MONO = '"Source Code Pro", monospace'
BAR = 16  # px: columnas finas con aire entre ellas
Y_AXIS = 40  # px reservados a las etiquetas del eje Y en las dos gráficas: así las columnas quedan alineadas


def set_charts(s: dict) -> tuple[alt.LayerChart, alt.LayerChart]:
    """(recorrido, duración) de una serie de workout-coach."""
    data, band, at = rows(s), baseline(s), fatigue_at(s)
    n, values = len(data), alt.Data(values=data)
    ticks = list(range(1, n + 1)) if n <= 20 else [1, *range(5, n + 1, 5)]
    x = alt.X("i:Q", title=None, scale=alt.Scale(domain=[0.5, n + 0.5], nice=False, zero=False),
              axis=alt.Axis(values=ticks, format="d", grid=False))
    color = alt.Color("status:N", title=None,
                      scale=alt.Scale(domain=["Correcta", "Con errores"], range=[COLORS["valid"], COLORS["fault"]]),
                      legend=alt.Legend(orient="top", direction="horizontal", symbolType="square"))
    tooltip = [alt.Tooltip("i:Q", title="Repetición"), alt.Tooltip("lo:Q", title="Ángulo mínimo (°)", format=".0f"),
               alt.Tooltip("hi:Q", title="Ángulo máximo (°)", format=".0f"),
               alt.Tooltip("duration:Q", title="Duración (s)", format=".1f"), alt.Tooltip("faults:N", title="Errores")]
    zone = [] if at is None else [
        alt.Chart(alt.Data(values=[{}])).mark_rect(color=COLORS["fatigue"], opacity=0.12)
        .encode(x=alt.datum(at - 0.5), x2=alt.datum(n + 0.5))]

    lows = [r["lo"] for r in data] + ([band["lo"]] if band else [])
    highs = [r["hi"] for r in data] + ([band["hi"]] if band else [])
    degrees = [max(0, math.floor(min(lows)) - 10), min(180, math.ceil(max(highs)) + 10)]
    reference = [] if band is None else [
        alt.Chart(alt.Data(values=[band])).mark_rect(color=COLORS["band"], opacity=0.07)
        .encode(y=alt.Y("lo:Q", title="Grados"), y2="hi:Q")]  # con title=None, el eje perdería su título
    bars = alt.Chart(values).mark_bar(size=BAR, cornerRadius=4).encode(
        x=x, y=alt.Y("lo:Q", title="Grados", scale=alt.Scale(domain=degrees, nice=False, zero=False),
                     axis=alt.Axis(minExtent=Y_AXIS)),
        y2="hi:Q", color=color, tooltip=tooltip)
    tempo = alt.Chart(values).mark_bar(size=BAR, cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
        x=x.title("Repetición"), y=alt.Y("duration:Q", title="Segundos", scale=alt.Scale(zero=True),
                                         axis=alt.Axis(minExtent=Y_AXIS, tickCount=3)),
        color=color.legend(None), tooltip=tooltip)
    return (_style(alt.layer(*zone, *reference, bars).properties(height=220)),
            _style(alt.layer(*zone, tempo).properties(height=88)))


def _style(chart: alt.LayerChart) -> alt.LayerChart:
    """Rejilla y ejes recesivos, cifras en mono: el dato es lo único que destaca. El ancho, el del contenedor; el
    alto, el del área de dibujo (con el "fit" que pone Streamlit, los ejes se comían el alto de la de duración)."""
    return (chart.properties(autosize=alt.AutoSizeParams(type="fit-x", contains="padding"))
            .configure_axis(labelFont=MONO, labelFontSize=12, labelColor=INK["muted"], titleFontSize=12,
                                 titleFontWeight=400, titleColor=INK["muted"], gridColor=INK["grid"],
                                 domainColor=INK["grid"], tickColor=INK["grid"])
            .configure_legend(labelColor=INK["secondary"], labelFontSize=13)
            .configure_view(stroke=None))
