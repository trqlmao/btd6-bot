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
    """Return the btd6_bot subpackages a module imports, by relative or absolute import."""
    package = path.parent.name
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            if node.level == 1:
                found.add(package)
            elif node.level == 2 and node.module:
                found.add(node.module.split(".")[0])
            elif node.level == 0 and (node.module or "").startswith("btd6_bot."):
                found.add(node.module.split(".")[1])
    return found & set(LAYERS)


def test_no_package_imports_one_above_it():
    problems = []
    for layer in LAYERS:
        allowed = PURE.get(layer) or set(LAYERS[LAYERS.index(layer) :])
        for path in (ROOT / layer).glob("*.py"):
            for used in imported_packages(path) - allowed:
                problems.append(f"{layer}/{path.name} imports {used}")
    assert not problems, problems
