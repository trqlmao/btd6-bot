"""Screen probes against made-up pictures."""

from PIL import Image

from btd6_bot.game import screens

POINTS = [{"fx": 0.25, "fy": 0.25}, {"fx": 0.75, "fy": 0.75}]


def picture(colour):
    return Image.new("RGB", (160, 90), colour)


def test_a_probe_matches_the_screen_it_was_recorded_on():
    probe = screens.sample(picture((40, 200, 60)), POINTS)
    assert probe[0]["rgb"] == [40, 200, 60]
    assert screens.matches(probe, picture((40, 200, 60)))


def test_small_colour_shifts_still_match_and_large_ones_do_not():
    probe = screens.sample(picture((40, 200, 60)), POINTS)
    assert screens.matches(probe, picture((50, 190, 70)))
    assert not screens.matches(probe, picture((40, 200, 160)))


def test_every_point_has_to_match():
    probe = screens.sample(picture((40, 200, 60)), POINTS)
    changed = picture((40, 200, 60))
    changed.putpixel((120, 67), (255, 255, 255))
    assert not screens.matches(probe, changed)


def test_seen_is_unknown_without_a_probe_or_a_picture(monkeypatch):
    probes = {"home": screens.sample(picture((1, 2, 3)), POINTS)}
    assert screens.seen(probes, "level_up", picture((1, 2, 3))) is None
    assert screens.seen(probes, "home", picture((1, 2, 3))) is True
    assert screens.seen(probes, "home", picture((200, 2, 3))) is False
    monkeypatch.setattr(screens, "grab", lambda: None)
    assert screens.seen(probes, "home") is None
