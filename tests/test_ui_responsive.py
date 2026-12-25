"""Responsive layout regression checks for the shared Streamlit UI."""

from seepsight.ui import CSS


def test_mobile_layout_wraps_columns_and_constrains_charts():
    assert "@media (max-width: 768px)" in CSS
    assert '[data-testid="stHorizontalBlock"]' in CSS
    assert "flex-wrap: wrap !important" in CSS
    assert '[data-testid="column"]' in CSS
    assert "flex: 1 1 280px !important" in CSS
    for chart in (
        "stPlotlyChart",
        "stVegaLiteChart",
        "stArrowVegaLiteChart",
        "stDeckGlJsonChart",
    ):
        assert f'[data-testid="{chart}"]' in CSS
        assert "max-width: 100%" in CSS


def test_mobile_data_tables_remain_horizontally_scrollable():
    assert '[data-testid="stDataFrame"]' in CSS
    assert '[data-testid="stTable"]' in CSS
    assert "overflow-x: auto" in CSS
    assert "-webkit-overflow-scrolling: touch" in CSS
