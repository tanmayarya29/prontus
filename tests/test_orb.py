import sys

import pytest

if sys.platform != "darwin":
    pytest.skip("the small icon is AppKit", allow_module_level=True)

from prontus.bar import aside


def test_the_small_icon_steps_away_from_the_pointer():
    assert aside(500, 48, 540, 0, 1440) == 440  # pointer on its right half: it goes left
    assert aside(500, 48, 505, 0, 1440) == 560


def test_it_never_leaves_the_screen():
    assert aside(1376, 48, 1380, 0, 1440) == 1316  # no room on the right
    assert aside(10, 48, 50, 0, 1440) == 70
