"""The package layers: each subpackage imports only the ones below it."""

import ast
from pathlib import Path

import btd6_bot

ROOT = Path(btd6_bot.__file__).parent
# Top to bottom. A package may import itself and anything later in the list.
LAYERS = ["app", "play", "human", "game", "core", "rules"]
# rules is pure game knowledge: settings, Win32 and input are off limits.
PURE = {"rules": {"rules"}}


def imported_packages(path):
    """Return the btd6_bot subpackages a module imports, by relative or absolute import.

    Relative imports are resolved from the module's own folder, so modules
    in nested packages (game/reader/) are checked too.
    """
    folders = list(path.parent.relative_to(ROOT).parts)
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                target = folders[: len(folders) - node.level + 1] + (node.module or "").split(".")
            elif (node.module or "").startswith("btd6_bot."):
                target = node.module.split(".")[1:]
            else:
                continue
            if target and target[0]:
                found.add(target[0])
    return found & set(LAYERS)


def test_no_package_imports_one_above_it():
    problems = []
    for layer in LAYERS:
        allowed = PURE.get(layer) or set(LAYERS[LAYERS.index(layer) :])
        for path in (ROOT / layer).rglob("*.py"):
            for used in imported_packages(path) - allowed:
                problems.append(f"{path.relative_to(ROOT)} imports {used}")
    assert not problems, problems
