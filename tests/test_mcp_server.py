"""The MCP server's tools, called the way a client would call them."""

import threading
from pathlib import Path

import anyio
import pytest
from conftest import SAFE, spot
from PIL import Image as Picture

from btd6_bot.app import control, mcp_server, views
from btd6_bot.core import settings
from btd6_bot.game import screens, snapshot, window
from btd6_bot.human import inputs
from btd6_bot.rules import camera, terrain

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


def test_starting_a_session_needs_live_input_too(served):
    controller, call = served
    controller.cfg["mcp_live_input"] = False
    with pytest.raises(ToolError, match="switched off"):
        call("start_session")
    assert not controller.running()


def test_the_live_flag_is_for_this_run_only(served):
    controller, _ = served
    controller.cfg["mcp_live_input"] = False
    controller.live_input_override = True
    assert controller.live_input()
    controller.save()
    assert settings.load()["mcp_live_input"] is False


def test_an_agent_can_tighten_limits_but_not_loosen_them(served):
    controller, call = served
    controller.set_limits(hours=2.0, daily_hours=6.0)
    call("set_limits", hours=1.0)
    for arguments in ({"hours": 0}, {"hours": 3.0}, {"daily_hours": 0}, {"daily_hours": 8.0}):
        with pytest.raises(ToolError, match="Only the user"):
            call("set_limits", **arguments)
    assert controller.cfg["session"]["hours"] == 1.0 and controller.cfg["session"]["daily_hours"] == 6.0


def test_clicks_and_keys_only_reach_a_loaded_match(served, monkeypatch):
    controller, call = served
    monkeypatch.setattr(controller.game, "state", lambda: None)
    for tool, arguments in (("click", {"fx": 0.5, "fy": 0.5}), ("press_key", {"key": "space"})):
        with pytest.raises(ToolError, match="No match"):
            call(tool, **arguments)
    assert controller.game.clicks == [] and controller.game.keys == []


def test_xp_targets_must_be_positive(served):
    _, call = served
    with pytest.raises(ToolError, match="positive"):
        call("set_xp_targets", targets={"ace": -5})


def test_read_tools_return_views_without_input(served):
    controller, call = served
    controller.game.saved_games = lambda: [
        {"map": "MonkeyMeadow", "difficulty": "Easy", "mode": "Standard", "round": 3, "won": False}
    ]
    controller.game.menu = lambda: {"name": "MainMenuUi", "in_game": False, "transitioning": False}
    controller.game.selection = lambda: None
    names = {tool.name for tool in anyio.run(mcp_server.build(controller).list_tools)}
    assert {"game_screen", "saved_games", "account_progress", "lifetime_stats", "match_towers"} <= names
    assert call("saved_games")
    assert call("game_screen")
    assert call("status")
    controller.game.towers = lambda: None
    with pytest.raises(ToolError, match="No match"):
        call("match_towers")
    assert controller.game.keys == [] and controller.game.clicks == []


FOOTPRINTS = {"BananaFarm": {"xWidth": 30.0, "yWidth": 30.0}}  # the fields as the game names them


@pytest.fixture
def recorded(served):
    """The served match with the readers of a recorded one: an ability bar, and Quiet Street's ground."""
    controller, call = served
    game = controller.game
    folder = Path(__file__).parent / "snapshots"
    bar = snapshot.load(folder / "abilities.json.gz").results
    street = snapshot.load(folder / "terrain.json.gz").results
    for reader in ("abilities", "ability_keys", "target_modes"):
        setattr(game, reader, lambda found=bar[reader]: found)
    game.terrain = lambda: street["terrain"]
    game.towers = lambda: bar["towers"]
    game.tower_model = lambda name: {
        "values": {"range": 40.0},
        "children": {"footprint": [{"values": FOOTPRINTS.get(name, {"radius": 6.0})}]},
    }
    return controller, call


def test_the_map_and_its_abilities_can_be_read(recorded):
    controller, _ = recorded
    game = controller.game
    found = views.map_ground(game)
    assert found["cost_to_remove_all"] == 500 + 3 * 250
    below = {one["name"]: (one["removed"], one["ground_below"]) for one in found["obstacles"]}
    assert below["RemovableIceBottom"] == (False, "water") and below["RemovableIceTop"][0]
    fans = [one for one in views.match_abilities(game) if one["name"] == "Super Monkey Fan Club"]
    assert len(fans) == 2 and {one["key"] for one in fans} == {"2"}
    car = next(one for one in found["obstacles"] if one["name"] == "RemovableCarC")["at"]
    spot_there = views.check_spot(game, "dart 0-2-4", car)
    assert spot_there["fits"] == "no" and spot_there["ground_without_obstacles"] == "land"


def test_a_tower_a_little_over_an_edge_fits_tightly(recorded):
    controller, _ = recorded
    game = controller.game
    street = snapshot.load(Path(__file__).parent / "snapshots" / "terrain.json.gz").results["towers"]
    at = next(tower["position"] for tower in street if tower["base"] == "DartMonkey")  # the game took it there
    game.towers = lambda: []
    assert views.check_spot(game, "dart", camera.to_point(*at))["fits"] == "tight"
    game.towers = lambda: [{"name": "DartMonkey", "position": at}]
    assert views.check_spot(game, "dart", camera.to_point(*at))["fits"] == "no"


def test_farm_spots_come_as_window_points(recorded):
    controller, _ = recorded
    game, road = controller.game, snapshot.load(Path(__file__).parent / "snapshots" / "abilities.json.gz").results
    game.terrain = lambda: road["terrain"]
    game.towers = lambda: []
    found = views.farm_spots(game)
    assert len(found["around"]) == 8 and all(0 < one["fx"] < 1 and 0 < one["fy"] < 1 for one in found["around"])


def test_the_empty_spot_is_open_ground_of_the_loaded_map(recorded):
    controller, _ = recorded
    at = views.empty_spot(controller.game)
    ground = controller.game.terrain()
    assert terrain.ground_at(ground["areas"], camera.fraction_to_world(at["fx"], at["fy"])) == "land"


def test_every_new_tool_answers(recorded):
    _, call = recorded
    for tool, arguments in (
        ("map_ground", {}),
        ("match_abilities", {}),
        ("check_spot", {"tower": "dart", "fx": 0.3, "fy": 0.35}),
    ):
        assert call(tool, **arguments)
    with pytest.raises(ToolError, match="no room"):
        call("farm_spots")


def test_named_actions_explain_what_they_cannot_do(recorded):
    controller, call = recorded
    for tool, arguments, why in (
        ("use_ability", {"tower_id": 83, "name": "Nope"}, "no ability"),
        ("remove_obstacle", {"name": "Tree"}, "no obstacle"),
        ("set_targeting", {"tower_id": 1, "mode": "Strong"}, "no tower"),
    ):
        with pytest.raises(ToolError, match=why):
            call(tool, **arguments)
    controller.game.cash = 100
    with pytest.raises(ToolError, match="more than the cash"):
        call("remove_obstacle", name="RemovableCarA")
    assert "gone already" in str(call("remove_obstacle", name="RemovableIceTop"))
    assert controller.game.keys == [] and controller.game.clicks == []


def test_the_named_live_tools_need_live_input(recorded):
    controller, call = recorded
    controller.cfg["mcp_live_input"] = False
    for tool, arguments in (
        ("use_ability", {"tower_id": 83, "name": "Super Monkey Fan Club"}),
        ("remove_obstacle", {"name": "RemovableCarA"}),
        ("set_targeting", {"tower_id": 83, "mode": "Strong"}),
    ):
        with pytest.raises(ToolError, match="switched off"):
            call(tool, **arguments)
    assert controller.game.keys == [] and controller.game.clicks == []
