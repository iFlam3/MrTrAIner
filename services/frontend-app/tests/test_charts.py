from frontend_app.charts import COLORS, set_charts
from test_series import rep, set_of


def layers(s, row):
    """Capas de la gráfica de recorrido (0) o de duración (1): dos gráficas con el mismo eje X, una sobre otra."""
    return set_charts(s)[row].to_dict()["layer"]


def marks(s, row):
    return [layer["mark"]["type"] for layer in layers(s, row)]


def test_each_rep_is_a_column_from_its_lowest_to_its_highest_angle():
    (bars,) = layers(set_of(rep(1), rep(2, lo=100, hi=168)), 0)
    assert (bars["mark"]["type"], bars["encoding"]["y"]["field"], bars["encoding"]["y2"]["field"]) == ("bar", "lo", "hi")
    assert bars["encoding"]["y"]["scale"]["domain"] == [82, 180]  # 10° de aire, sin pasar de 180
    assert {t["field"] for t in bars["encoding"]["tooltip"]} >= {"i", "lo", "hi", "duration", "faults"}


def test_faulty_reps_take_the_fault_color_and_the_rest_stay_neutral():
    (bars,) = layers(set_of(rep(1), rep(2, faults=["Baja más"])), 0)
    scale = bars["encoding"]["color"]["scale"]
    assert dict(zip(scale["domain"], scale["range"])) == {"Correcta": COLORS["valid"], "Con errores": COLORS["fault"]}


def test_band_of_the_first_three_appears_from_the_third_rep():
    assert marks(set_of(rep(1), rep(2), rep(3)), 0) == ["rect", "bar"]


def test_fatigue_zone_covers_both_charts_from_the_fatigued_rep():
    s = set_of(*(rep(n) for n in range(8, 15)), fatigue_from=13)
    assert marks(s, 0) == ["rect", "rect", "bar"] and marks(s, 1) == ["rect", "bar"]
    zone = layers(s, 1)[0]
    assert (zone["encoding"]["x"]["datum"], zone["encoding"]["x2"]["datum"]) == (5.5, 7.5)
    assert zone["mark"]["color"] == COLORS["fatigue"]


def test_tempo_bars_grow_from_zero():
    bars = layers(set_of(rep(1), rep(2, duration=2.6)), 1)[-1]
    assert bars["encoding"]["y"]["field"] == "duration" and bars["encoding"]["y"]["scale"]["zero"] is True


def test_both_charts_share_the_rep_axis():
    s = set_of(rep(1), rep(2), rep(3))
    top, bottom = (layers(s, row)[-1]["encoding"] for row in (0, 1))
    assert top["x"]["scale"] == bottom["x"]["scale"] == {"domain": [0.5, 3.5], "nice": False, "zero": False}
    assert top["y"]["axis"]["minExtent"] == bottom["y"]["axis"]["minExtent"]  # mismo margen: columnas alineadas


def test_heights_are_of_the_plot_not_eaten_by_the_axes():
    # Sin autosize propio, Streamlit pone "fit": el alto incluiría los ejes y la de duración se quedaba en 0 px.
    for chart in set_charts(set_of(rep(1), rep(2))):
        assert chart.to_dict()["autosize"] == {"type": "fit-x", "contains": "padding"}


def test_both_y_axes_keep_their_title_so_the_columns_line_up():
    # Una capa con title=None borra el título al fusionar: ese eje ocupa menos y las columnas se desalinean.
    s = set_of(rep(1), rep(2), rep(3), rep(4))
    for row, title in [(0, "Grados"), (1, "Segundos")]:
        assert {layer["encoding"]["y"].get("title") for layer in layers(s, row) if "y" in layer["encoding"]} == {title}
