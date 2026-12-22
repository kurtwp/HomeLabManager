"""Usage bars are drawn with classes the theme actually defines."""

from app.pages.components import bar_colour
from app.pages.theme import CSS


def test_every_bar_colour_is_defined_by_the_theme():
    for percent in (0, 28.3, 60, 85, 100):
        assert f".{bar_colour(percent)} {{" in CSS
