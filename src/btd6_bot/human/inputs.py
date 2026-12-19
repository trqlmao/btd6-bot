"""Human-like mouse and keyboard input, sent only while BTD6 is focused: the one door to the mouse and keys.

Every click and key press first checks that BTD6 is the foreground window
and do-not-disturb is off. If not, the user is called (beep and taskbar
flash, unless sound is off or do-not-disturb is on) and the bot waits; it
never takes focus itself and never types or clicks into another window.

Hold F10, or put the mouse in the top-left screen corner, to stop. Hold F9
to stop once the current match is over. F8 pauses and resumes. F7 turns
do-not-disturb on and off.

The work is split by concern: `state` (requests and session settings),
`motion` (cursor, clicks, keys), `alerts` (calling the user) and `habits`
(the idle cursor). Callers use this module only.
"""

from .alerts import ALERT_TONES, beep, release_user, snapshot, summon
from .habits import IDLE_HABITS, MOODS, idle, pick_mood
from .motion import (
    CLICK_SPREAD,
    TREMOR,
    HandsOff,
    approach,
    click,
    mouse_is_ours,
    move,
    on_target,
    press,
    tab_out,
    tap,
    tremor,
)
from .motion import take_mouse as call_user
from .state import FINISH_KEY, KEYS_HELP, PAUSE_KEY, QUIET_KEY, STOP_KEY, Stop, check_stop, sleep, state

reset_requests = state.reset
request_stop = state.request_stop
request_finish = state.request_finish
set_paused = state.set_paused
set_quiet = state.set_quiet

__all__ = [
    "ALERT_TONES",
    "CLICK_SPREAD",
    "FINISH_KEY",
    "IDLE_HABITS",
    "KEYS_HELP",
    "MOODS",
    "PAUSE_KEY",
    "QUIET_KEY",
    "STOP_KEY",
    "TREMOR",
    "HandsOff",
    "Stop",
    "approach",
    "beep",
    "call_user",
    "check_stop",
    "click",
    "idle",
    "mouse_is_ours",
    "move",
    "on_target",
    "pick_mood",
    "press",
    "release_user",
    "request_finish",
    "request_stop",
    "reset_requests",
    "set_paused",
    "set_quiet",
    "sleep",
    "snapshot",
    "state",
    "summon",
    "tab_out",
    "tap",
    "tremor",
]
