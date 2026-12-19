"""Reader of the loaded map's ground: areas, what blocks sight, obstacles that can be removed, and the track.

Positions are (x, y) in world units, as everywhere in the simulation.
rules/terrain.py works out what fits where and what a tower can see.
"""

import struct

from ..process import ARRAY_ITEMS, or_none

# AreaType, in the order the game declares it.
AREA_TYPES = ("track", "water", "land", "unplaceable", "ice", "removable", "waterMermonkey", "shallowWater")
CIRCLE = "<4f"  # x, y, height, radius
CORNER = "<2f"
TRACK_POINT = "<8x2f32x"  # PointInfo: the point's x and y lie after its id


class TerrainReader:
    """Reads the map of the loaded match."""

    @or_none
    def terrain(self):
        """Return the loaded map's ground, or None outside a match.

        {map, areas, sight_blockers, removables, tracks}:
        areas           [{id, type, points, holes, blocks_sight, disabled}], later ones lie on top
        sight_blockers  [{area (id), position, radius}]: circles no tower sees through,
                        unless it ignores them
        removables      [{name, cost, cost_step, position, active, clears_area, areas (ids)}]
        tracks          [[(x, y), ...]], one list of points per path in use
        """
        process = self.process
        simulation = self._simulation()
        if simulation is None:
            return None
        model = process.follow(simulation, "map", "mapModel")

        def each(field):
            return process.pointers(process.follow(model, field) or 0)

        return {
            "map": process.string_field(model, "mapName"),
            "areas": [self._area(area) for area in each("areas")],
            "sight_blockers": [self._blocker(one) for one in each("blockers") if not self._flag(one, "isDisabled")],
            "removables": [self._removable(one) for one in each("removeables")],
            "tracks": [self._structs(process.follow(path, "points"), TRACK_POINT)
                       for path in each("paths") if self._flag(path, "isActive")],
        }  # fmt: skip

    def _structs(self, managed_array, fmt):
        """Return the items of an array of value types in struct format `fmt`, read in one go."""
        size = self.process.array_count(managed_array) * struct.calcsize(fmt)
        return list(struct.iter_unpack(fmt, self.process.read(managed_array + ARRAY_ITEMS, size))) if size else []

    def _outline(self, polygon):
        """Return the corners of a game Polygon."""
        return self._structs(self.process.follow(polygon, "points"), CORNER)

    def _area(self, area):
        """Return one AreaModel as terrain() lists it."""
        process = self.process
        kind = self._int(area, "type")
        return {
            "id": self._int(area, "id"),
            "type": AREA_TYPES[kind] if 0 <= kind < len(AREA_TYPES) else str(kind),
            "points": self._outline(process.follow(area, "polygon")),
            "holes": [self._outline(hole) for hole in process.pointers(process.follow(area, "holes") or 0)],
            "blocks_sight": self._flag(area, "isBlocker"),
            "disabled": self._flag(area, "isDisabled"),
        }

    def _blocker(self, blocker):
        """Return one BlockerModel as terrain() lists it."""
        data = self.process.read(self.process.field(blocker, "circle"), struct.calcsize(CIRCLE))
        x, y, _, radius = struct.unpack(CIRCLE, data)
        return {"area": self._int(blocker, "parentId"), "position": (x, y), "radius": radius}

    def _removable(self, removable):
        """Return one RemoveableModel as terrain() lists it."""
        process = self.process
        values = process.values(removable, "removealCost", "useRemovealCostIncreaseModifier",
                                "removealCostIncreaseModifier", "isActive", "destroyArea", "ids")  # fmt: skip
        corner = process.read(process.field(removable, "position"), struct.calcsize(CORNER))
        ids, count = values["ids"], process.array_count(values["ids"])
        return {
            "name": process.string_field(removable, "objecName"),
            "cost": values["removealCost"],
            "cost_step": values["removealCostIncreaseModifier"] if values["useRemovealCostIncreaseModifier"] else 0,
            "position": struct.unpack(CORNER, corner),
            "active": values["isActive"],
            "clears_area": values["destroyArea"],
            "areas": [process.i32(ids + ARRAY_ITEMS + 4 * index) for index in range(count)],
        }
