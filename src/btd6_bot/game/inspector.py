"""Browse live game objects by path, to find out where a value lives.

A path starts at a root and goes on by field name or index:

    sim.bloonManager.activeBloonCount
    model.towers[0].behaviors[7].weapons[0].rate
    0x1F2A3B4C50.cash

A property's `<name>k__BackingField` may be written as `name`. Reads only,
like everything in this package; there is no way to set a value.
"""

import re

from .process import KIND_STRING

ROOTS = {
    "ingame": lambda game: game._ingame(),
    "sim": lambda game: game._simulation(),
    "match": lambda game: game._match_model(),
    "model": lambda game: game._model(),
    "data": lambda game: game._game_data(),
    "game": lambda game: game._game(),
    "ui": lambda game: game._context(),
}
STEP = re.compile(r"\.([^.\[\]]+)|\[(\d+)\]")
MAX_LISTED = 50  # items of one collection shown by describe


class BadPath(LookupError):
    """A path that does not lead anywhere, with the step that failed."""


def members_by_name(process, obj):
    """Return {short name: (field name, Member)} of an object."""
    return {short(name): (name, member) for name, member in process.object_members(obj).items()}


def short(name):
    """Return a field's name without the compiler's wrapping of a property."""
    return name[1 : name.index(">")] if name.startswith("<") and ">" in name else name


def elements(process, obj):
    """Return the object pointers in an array, List or Dictionary, or None if `obj` is none of them."""
    name = process.class_name(obj) or ""
    if name.endswith("[]"):
        return process.pointers(obj)
    fields = process.object_fields(obj)
    if "_items" in fields:
        return process.items(obj)
    if "_entries" in fields:
        return [value for _, value in process._entries(obj)]
    return None


def resolve(game, path):
    """Return (is_object, value) at `path`; raises BadPath when a step leads nowhere."""
    process = game.process
    root = re.match(r"[^.\[]+", path.strip())
    if not root:
        raise BadPath("a path starts with a root: " + ", ".join(ROOTS) + " or an address")
    name, rest = root.group(), path.strip()[root.end() :]
    if name.lower().startswith("0x"):
        here = int(name, 16)
    elif name in ROOTS:
        here = ROOTS[name](game)
    else:
        raise BadPath(f"no root called {name}; use {', '.join(ROOTS)} or an address")
    if not here:
        raise BadPath(f"{name} is not there right now")
    steps = list(STEP.finditer(rest))
    if "".join(step.group() for step in steps) != rest:
        raise BadPath(f"cannot read {rest!r}; write .field or [index]")
    is_object, done = True, name
    for step in steps:
        if not is_object or not here:
            raise BadPath(f"{done} is {'null' if is_object else 'a plain value'}")
        is_object, here = take(process, here, step, done)
        done += step.group()
    return is_object, here


def take(process, obj, step, done):
    """Return (is_object, value) one step on from `obj`, which `done` led to."""
    field, index = step.groups()
    if index is not None:
        found = elements(process, obj)
        if found is None:
            raise BadPath(f"{done} is not a collection")
        if int(index) >= len(found):
            raise BadPath(f"{done} has {len(found)} items")
        return True, found[int(index)]
    named = members_by_name(process, obj)
    full, member = named.get(short(field), (None, None))
    if member is None:
        raise BadPath(f"{done} ({process.class_name(obj)}) has no field {field}")
    return member.is_pointer, process.values(obj)[full]


def show(process, is_object, value):
    """Return one value as text: a pointer with its class, a string in quotes."""
    if not is_object:
        return f"{value:g}" if isinstance(value, float) else repr(value)
    if not value:
        return "null"
    name = process.class_name(value)
    count = elements(process, value) if name else None
    return f"0x{value:X} {name or '?'}" + (f" ({len(count)})" if count is not None else "")


def describe(process, obj):
    """Return lines showing an object: its fields with values, or a collection's items."""
    lines = [show(process, True, obj)]
    found = elements(process, obj)
    if found is not None:
        lines += [f"  [{index}] {show(process, True, item)}" for index, item in enumerate(found[:MAX_LISTED])]
        return lines + ([f"  ... {len(found) - MAX_LISTED} more"] if len(found) > MAX_LISTED else [])
    values = process.values(obj)
    for name, member in sorted(process.object_members(obj).items(), key=lambda item: item[1].offset):
        # A string that is null reads as None, which show would print as a plain None.
        text = "null" if member.kind == KIND_STRING and values[name] is None else None
        lines.append(
            f"  +0x{member.offset:03X} {short(name)}: {text or show(process, member.is_pointer, values[name])}"
        )
    return lines


def describe_class(process, klass):
    """Return lines listing the fields a class declares, statics with their values."""
    lines = []
    base = process.static_base(klass)
    for name, member in sorted(process.members(klass).items(), key=lambda item: (item[1].is_static, item[1].offset)):
        text = ""
        if member.is_static and base:
            raw = process.unpack(base + member.offset, member.format)
            value = process.string(raw) if member.kind == KIND_STRING else raw
            text = ": " + show(process, member.is_pointer, value)
        lines.append(f"  {'static ' if member.is_static else ''}+0x{member.offset:03X} {short(name)}{text}")
    return lines


def look(game, path):
    """Return lines showing whatever is at `path`."""
    is_object, value = resolve(game, path)
    return describe(game.process, value) if is_object and value else [show(game.process, is_object, value)]


def changes(game, path, last):
    """Return ({field: text} at `path` now, lines that differ from `last`)."""
    lines = look(game, path)
    now = {line.split(":", 1)[0].strip(): line.strip() for line in lines}
    return now, [line for key, line in now.items() if last.get(key) != line]
