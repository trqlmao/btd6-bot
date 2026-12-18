import pytest

from btd6_farm import window


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Keep settings and history out of the real user folder."""
    monkeypatch.setenv("BTD6_FARM_HOME", str(tmp_path))


@pytest.fixture
def game_window(monkeypatch):
    """A 1600x900 game window at (100, 50), without a running game."""
    monkeypatch.setattr(window, "rect", lambda: (100, 50, 1600, 900))
