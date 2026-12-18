"""The MCP server's tools, called the way a client would call them."""

import threading

import anyio
import pytest
from conftest import SAFE, spot
from PIL import Image as Picture

from btd6_bot.app import control, mcp_server
from btd6_bot.core import settings
from btd6_bot.game import screens, window
from btd6_bot.human import inputs

pytest.importorskip("mcp")
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402


@pytest.fixture
def served(make_game, monkeypatch):
    """A server on a fake match that is loaded, with the game focused."""
    cfg = settings.load()
    cfg["maps"]["monkey_meadow"]["spots"] = {"wizard": spot(7), "ninja": spot(8), "safe": SAFE}
    cfg["maps"]["monkey_meadow"]["lists"] = {"farm": [spot(0)]}
    cfg["mcp_live_input"] = True
    controller = control.Controller(cfg)
    controller.game = make_game(2000)
    monkeypatch.setattr(window, "is_focused", lambda: True)
    server = mcp_server.build(controller)

    def call(tool, **arguments):
        return anyio.run(server.call_tool, tool, arguments)

    return controller, call


def test_the_tool_list_covers_session_and_live_control(served):
    controller, _ = served
    names = {tool.name for tool in anyio.run(mcp_server.build(controller).list_tools)}
    assert {
        "status",
        "start_session",
        "stop_session",
        "set_rotation",
        "screenshot",
        "place_tower",
        "press_key",
    } <= names


def test_place_and_upgrade_report_what_went_through(served):
    controller, call = served
    call("place_tower", tower="druid", fx=0.3, fy=0.5)
    call("upgrade_tower", fx=0.3, fy=0.5, top=2, bottom=1)
    assert [key for key, _ in controller.game.placed] == ["g"]
    assert sorted(controller.game.upgrades) == [",", ",", "/"]
    assert controller.game.cash == 2000 - 400 - 3 * 250


def test_live_tools_refuse_without_focus(served, monkeypatch):
    _, call = served
    monkeypatch.setattr(window, "is_focused", lambda: False)
    with pytest.raises(ToolError, match="not focused"):
        call("click", fx=0.5, fy=0.5)


def test_live_tools_are_off_until_the_user_allows_them(served):
    controller, call = served
    controller.cfg["mcp_live_input"] = False
    for tool, arguments in (
        ("click", {"fx": 0.5, "fy": 0.5}),
        ("press_key", {"key": "space"}),
        ("place_tower", {"tower": "druid", "fx": 0.3, "fy": 0.5}),
        ("upgrade_tower", {"fx": 0.3, "fy": 0.5, "top": 1}),
        ("sell_tower", {"fx": 0.3, "fy": 0.5}),
    ):
        with pytest.raises(ToolError, match="switched off"):
            call(tool, **arguments)
    assert controller.game.keys == [] and controller.game.clicks == []
    assert call("game_state")  # reading still works


def test_live_tools_refuse_while_something_else_is_driving(served):
    _, call = served
    holding, release = threading.Event(), threading.Event()

    def other_driver():
        with control.driving():
            holding.set()
            release.wait(5)

    thread = threading.Thread(target=other_driver)
    thread.start()
    holding.wait(5)
    try:
        with pytest.raises(ToolError, match="already driving"):
            call("press_key", key="space")
    finally:
        release.set()
        thread.join()
    call("press_key", key="space")


def test_only_game_keys_and_window_positions_are_accepted(served):
    _, call = served
    for key in ("alt+f4", "win", "ctrl+w"):
        with pytest.raises(ToolError, match="not allowed"):
            call("press_key", key=key)
    with pytest.raises(ToolError, match="fractions"):
        call("click", fx=1.5, fy=0.5)
    assert mcp_server.allowed_key("space") and mcp_server.allowed_key("q")


def test_a_stop_key_during_a_tool_is_reported(served, monkeypatch):
    _, call = served

    def stopped(*args, **kwargs):
        raise inputs.Stop

    monkeypatch.setattr(inputs, "click", stopped)
    with pytest.raises(ToolError, match="Stopped by the user"):
        call("click", fx=0.5, fy=0.5)


def test_strategies_can_be_read_written_and_chosen(served):
    controller, call = served
    toml = 'map = "monkey_meadow"\ndifficulty = "easy"\nmode = "standard"\n[[steps]]\ndo = "start"\n'
    call("write_strategy", name="mine", toml=toml)
    assert (settings.home() / "strategies" / "mine.toml").exists()
    call("use_strategy", name="mine")
    assert controller.cfg["strategy"] == "mine"
    with pytest.raises(ToolError, match="unknown step"):
        call("write_strategy", name="bad", toml=toml.replace("start", "dance"))
    with pytest.raises(ToolError, match="letters, digits"):
        call("write_strategy", name="../evil", toml=toml)
    assert not (settings.home() / "strategies" / "bad.toml").exists()


def test_settings_tools_change_the_saved_config(served):
    _, call = served
    call("set_rotation", rotation="ace:2-0-3")
    call("set_xp_targets", targets={"ace": 900000})
    call("set_limits", hours=1.0)
    saved = settings.load()
    assert saved["rotation"] == [{"tower": "ace", "upgrades": "2-0-3"}]
    assert saved["xp_targets"] == {"ace": 900000}
    assert saved["session"]["hours"] == 1.0


def test_screenshot_returns_a_scaled_picture(served, monkeypatch):
    _, call = served
    monkeypatch.setattr(screens, "grab", lambda: Picture.new("RGB", (2560, 1440), (10, 20, 30)))
    assert call("screenshot")
    monkeypatch.setattr(screens, "grab", lambda: None)
    with pytest.raises(ToolError, match="minimised"):
        call("screenshot")
