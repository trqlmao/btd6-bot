"""What the bot reads from BTD6: match state, the player's profile and the game's model.

Every reader resolves fields by name through `process.Process`, and
returns None (or an empty answer) when memory does not read cleanly, so a
game update that renames a field degrades a feature instead of crashing
the bot. `Game` composes one mixin per area:

    base.py     GameBase: process, class lookup, game_data.json, roots
    data.py     DataReader: maps, rounds, income, bloons, heroes, prices
    models.py   ModelReader: what towers and bloons are built from
    account.py  AccountReader: profile, XP, heroes owned, knowledge, keys
    menus.py    MenuReader: menu screens
    match.py    MatchReader: match state, match info, fast-forward
    field.py    FieldReader: bloons, bananas, tower totals and buffs
    terrain.py  TerrainReader: land, water, blocked sight, obstacles, track
"""

from ..process import CLASS_NAME
from .account import EFFECTS, GAME_SETTINGS, AccountReader
from .base import CLASSES, GameBase
from .data import ANCESTRY_DEPTH, HERO_MAX_LEVEL, PARAGON_DEGREES, PARAGON_RULES, DataReader
from .field import FieldReader
from .match import MatchReader
from .menus import MenuReader
from .models import ModelReader
from .terrain import TerrainReader


class Game(TerrainReader, FieldReader, MatchReader, MenuReader, AccountReader, ModelReader, DataReader, GameBase):
    """The running game: match state from the InGame singleton, the rest from the profile and model."""


__all__ = [
    "ANCESTRY_DEPTH",
    "CLASSES",
    "CLASS_NAME",
    "EFFECTS",
    "GAME_SETTINGS",
    "HERO_MAX_LEVEL",
    "PARAGON_DEGREES",
    "PARAGON_RULES",
    "Game",
]
