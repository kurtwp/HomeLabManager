"""Charts take their text colours from the theme."""

from app.pages.theme import THEMES, TOKENS, paint_chart


def _rgb(name: str, theme: str) -> str:
    return f"rgb({TOKENS[name][list(THEMES).index(theme)].replace(' ', ',')})"


def test_text_colours_follow_the_theme():
    options = {"legend": {}, "xAxis": {}, "series": [{"type": "pie"}]}
    for theme in THEMES:  # repainting the same dict is what switching themes does
        paint_chart(options, theme)
        assert options["legend"]["textStyle"]["color"] == _rgb("fg", theme)
        assert options["xAxis"]["axisLabel"]["color"] == _rgb("muted", theme)
        assert options["series"][0]["label"] == {"color": _rgb("fg", theme), "textBorderWidth": 0}
