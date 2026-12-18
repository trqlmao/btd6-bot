"""Debug commands for reading the game's memory; nothing is ever written.

python -m btd6_bot.game class InGame [ns]  list matching classes and their static fields
python -m btd6_bot.game obj 0x1234ABCD     show an object's class and field values
python -m btd6_bot.game state              print the live match state once per second
python -m btd6_bot.game profile            print tower XP and the settings the bot reads
"""

import sys
import time

from .process import Process
from .reader import Game


def main(argv):
    """Run the debug command in `argv`, as described in the module docstring."""
    if argv == ["state"]:
        game = Game()
        while True:
            print(game.state() or "not in a match")
            time.sleep(1)
    if argv == ["profile"]:
        game = Game()
        print(f"auto start: {game.auto_start()}   fast forward: {game.fast_forward()}")
        for tower, xp in sorted(game.all_tower_xp().items(), key=lambda item: -item[1]):
            if xp:
                print(f"  {tower:<20} {xp:>12,}")
        return
    wanted = len(argv) == 2 or (len(argv) == 3 and argv[0] == "class")
    if not wanted or argv[0] not in ("class", "obj"):
        sys.exit(__doc__)
    process = Process()
    if argv[0] == "class":
        # The type-table index answers in about a second; find_classes scans only without it.
        for klass, namespace in process.find_classes(argv[1], argv[2] if len(argv) == 3 else None):
            static = process.static_base(klass)
            print(f"\n{namespace}.{argv[1]} @ 0x{klass:X}  static_fields=0x{static or 0:X}")
            print("\n".join(process.describe(static, klass, static=True)))
    else:
        obj = int(argv[1], 16)
        print(f"{process.class_name(obj)} @ 0x{obj:X} (fields of its own class only)")
        print("\n".join(process.describe(obj, process.u64(obj), static=False)))


if __name__ == "__main__":
    main(sys.argv[1:])
