"""Reader of the game's behaviour models: what every tower and bloon is built from.

A tower model is a tree: attacks hold weapons, weapons hold projectiles,
projectiles hold their damage, and support buffs, banana output, discounts
and abilities are further behaviours. The tree is read generically, as plain
data, so a new tower or behaviour needs no code here. What the numbers mean
is worked out elsewhere, without the game.
"""

from ..process import ARRAY_ITEMS, or_none

MAX_DEPTH = 12  # deeper than any tower; a sub-tower's own tree ends here too
# Models about looks and sound, by a word in the class name.
COSMETIC = ("Sound", "Effect", "Display", "Animation", "Emote")
# Fields about looks or the engine's own bookkeeping.
IGNORED_FIELDS = {
    "_name", "_nodeNumber", "animation", "animationOffset", "animationSpeed", "childDependants",
    "display", "emoteSpriteLarge", "emoteSpriteSmall", "icon", "icon3D", "instaIcon", "isBakable",
    "isTower", "mods", "modelName", "portrait", "runtimeTypeIndex", "towerTheme",
}  # fmt: skip
BLOON_FIELDS = {
    "base": "baseId",
    "health": "maxHealth",
    "speed": "speed",
    "radius": "radius",
    "camo": "isCamo",
    "regrow": "isGrow",
    "fortified": "isFortified",
    "moab": "isMoab",
    "boss": "isBoss",
    "properties": "bloonProperties",
    "leak_damage": "leakDamage",
}


class ModelReader:
    """Reads the models of towers and bloons, the match's own when one is loaded."""

    def _current_model(self):
        """Return the loaded match's model, or the game's outside a match.

        A match's model has its difficulty, mode and knowledge applied.
        """
        return self._match_model() or self._model()

    @or_none
    def tower_names(self):
        """Return the name of every tower model, such as "DartMonkey-204", or None."""
        return sorted(self._tower_addresses())

    def _tower_addresses(self):
        """Return {tower name: model address}, indexed once per model."""
        model = self._current_model()
        if self._tower_index[0] != model:
            self._tower_index = (model, self._towers_and_upgrades(model)[0])
        return self._tower_index[1]

    @or_none
    def tower_model(self, name):
        """Return the model tree of tower `name`, or None.

        A node is {"class", "values": {field: number, text or list},
        "children": {field: [nodes]}}. Values that are zero, false or empty
        are left out, as are looks and sounds. JSON can hold all of it.
        """
        address = self._tower_addresses().get(name)
        return self._node(address) if address else None

    def _node(self, obj, depth=0):
        """Return the tree below model `obj`, or None for one that only concerns looks."""
        process = self.process
        name = process.class_name(obj)
        if not name or depth > MAX_DEPTH or any(word in name for word in COSMETIC):
            return None
        values, children = {}, {}
        members = process.object_members(obj)
        for field, value in process.values(obj).items():
            if not value or field in IGNORED_FIELDS:
                continue
            if not members[field].is_pointer:
                values[field] = round(value, 6) if isinstance(value, float) else value
                continue
            held = process.class_name(value) or ""
            if held.endswith("Model[]"):
                nodes = [self._node(item, depth + 1) for item in process.pointers(value)]
            elif held.endswith("Model"):
                nodes = [self._node(value, depth + 1)]
            else:
                plain = self._plain_array(value, held)
                if plain:
                    values[field] = plain
                continue
            if any(nodes):
                children[field] = [node for node in nodes if node]
        return {"class": name, "values": values, "children": children}

    def _plain_array(self, address, held):
        """Return a string or int array as a list, or None for any other object."""
        process = self.process
        if held == "String[]":
            return [process.string(item) for item in process.pointers(address)]
        if held == "Int32[]":
            return [process.i32(address + ARRAY_ITEMS + 4 * index) for index in range(process.array_count(address))]
        return None

    @or_none
    def bloon_models(self, base=False):
        """Return {bloon id: traits} for every bloon, or None.

        As they are in the loaded match, or with `base` before any
        difficulty, mode or knowledge changed them.

        Traits are the keys of BLOON_FIELDS plus tags and children (the
        bloon ids it spawns when popped). `properties` is the game's bit
        mask of damage types the bloon shrugs off.
        """
        process = self.process
        found = {}
        for address in process.pointers(process.follow(self._model() if base else self._current_model(), "bloons")):
            values = process.values(address)
            found[values["id"]] = {
                **{key: values[field] for key, field in BLOON_FIELDS.items()},
                "tags": [process.string(tag) for tag in process.pointers(values["tags"])],
                "children": self._bloon_children(values["behaviors"]),
            }
        return found or None

    def _bloon_children(self, behaviors):
        """Return the bloon ids spawned by a bloon's behaviours, in order."""
        process = self.process
        return [
            process.string(child)
            for behavior in process.pointers(behaviors)
            if process.class_name(behavior) == "SpawnChildrenModel"
            for child in process.pointers(process.follow(behavior, "children") or 0)
        ]
