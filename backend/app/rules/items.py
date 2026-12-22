"""Follows bags, laptops and phones: who is with them, and whether they are left or taken.

An item is recognised again by where it is, not by its track number, because small things are often
missed for a moment. Nothing here says that an item is dangerous.
"""

import itertools
from dataclasses import dataclass, field
from typing import Any

from app.rules.geometry import Point
from app.vision.classes import GROUP_OF, ITEM_GROUPS

Box = tuple[float, float, float, float]
# Someone this close, in heights of that person, is with the item.
NEAR = 0.6
# How long someone must be close before they count as being with an item.
WITH_SECONDS = 1.0
# An item that moves less than this part of its own size stays where it is.
MOVED = 0.5
# An item in the same place that was missed this long is still the same one.
MISSED_SECONDS = 20.0


@dataclass
class Item:
    id: int
    group: str
    class_name: str
    box: Box
    first_seen: float
    last_seen: float
    still_since: float
    session: str
    number: int
    confidence: float
    # Track number of a person -> how long they were close, and when last.
    company: dict[int, list[float]] = field(default_factory=dict)
    alone_since: float | None = None
    # Time during which the place was in plain view without the item.
    missing_since: float | None = None
    # People who were in front of or at the item when it was last seen.
    last_near: list[int] = field(default_factory=list)
    seen: int = 1

    @property
    def owner(self) -> int | None:
        """The person who was close for longest. An assumption, not a fact about property."""
        known = {n: c for n, c in self.company.items() if c[0] >= WITH_SECONDS}
        return max(known, key=lambda n: known[n][0]) if known else None


class ItemTracker:
    def __init__(self) -> None:
        self.items: list[Item] = []
        self._ids = itertools.count(1)
        self._at: float | None = None
        self._session = ""

    def observe(
        self, session_id: str, at: float, tracks: list[dict[str, Any]], size: list[int]
    ) -> None:
        """Updates `items` and adds `with_person` to each item that someone is with."""
        if session_id != self._session:
            self.items, self._session = [], session_id
            self._at = None
        elapsed = min(at - self._at, 1.0) if self._at is not None else 0.0
        self._at = at
        shape = size[0] / size[1]
        visible = [t for t in tracks if not t["lost"]]
        people = [t for t in visible if t["class_name"] == "person"]
        found = set()
        for track in visible:
            group = GROUP_OF[track["class_name"]]
            if group not in ITEM_GROUPS:
                continue
            item = self._match(track, group, at, found)
            found.add(item.id)
            near = [p["number"] for p in people if _distance(p["box"], track["box"], shape) <= NEAR]
            for number in near:
                company = item.company.setdefault(number, [0.0, at])
                company[0], company[1] = company[0] + elapsed, at
            item.last_near = near
            item.alone_since = None if near else item.alone_since or at
            track["with_person"] = next((n for n in near if n == item.owner), None)
        blockers = [t for t in visible if GROUP_OF[t["class_name"]] not in ITEM_GROUPS]
        for item in self.items:
            if item.id in found:
                item.missing_since = None
            elif any(_covers(t["box"], item.box) for t in blockers):
                item.missing_since = None  # Hidden, so nothing can be said about it.
                near = [t["number"] for t in people if _covers(t["box"], item.box)]
                item.last_near = near or item.last_near
            else:
                item.missing_since = item.missing_since or at
        self.items = [
            i
            for i in self.items
            if i.missing_since is None or at - i.missing_since <= MISSED_SECONDS
        ]

    def _match(self, track: dict[str, Any], group: str, at: float, taken: set[int]) -> Item:
        box: Box = tuple(track["box"])
        options = [i for i in self.items if i.group == group and i.id not in taken]
        item = next((i for i in options if i.number == track["number"]), None)
        if item is None:
            still = [(i, _overlap(i.box, box)) for i in options if at - i.last_seen > 0.05]
            item = max((o for o in still if o[1] >= 0.3), key=lambda o: o[1], default=(None,))[0]
        if item is None:
            item = Item(
                next(self._ids),
                group,
                track["class_name"],
                box,
                at,
                at,
                at,
                self._session,
                track["number"],
                track["confidence"],
            )
            self.items.append(item)
            return item
        width, height = item.box[2] - item.box[0], item.box[3] - item.box[1]
        (x1, y1), (x2, y2) = _centre(item.box), _centre(box)
        if abs(x2 - x1) > MOVED * width or abs(y2 - y1) > MOVED * height:
            item.box, item.still_since = box, at
        item.number, item.last_seen, item.confidence = track["number"], at, track["confidence"]
        item.seen += 1
        return item


def _centre(box: Box) -> Point:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def _overlap(a: Box, b: Box) -> float:
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    areas = sum((c[2] - c[0]) * (c[3] - c[1]) for c in (a, b))
    return shared / max(areas - shared, 1e-9)


def _distance(person: Box, item: Box, shape: float) -> float:
    """Gap between the boxes, in heights of the person. `shape` is width by height of a picture."""
    across = max(item[0] - person[2], person[0] - item[2], 0.0) * shape
    along = max(item[1] - person[3], person[1] - item[3], 0.0)
    # Things further back in the room are higher up in the picture, so the feet count as well.
    depth = abs(person[3] - item[3]) if item[3] > person[3] or across > 0 else 0.0
    height = max(person[3] - person[1], 1e-6)
    return float((across**2 + max(along, depth * 0.5) ** 2) ** 0.5 / height)


def _covers(box: Box, item: Box) -> bool:
    """Whether at least a quarter of the place of the item is behind the box."""
    width = min(box[2], item[2]) - max(box[0], item[0])
    height = min(box[3], item[3]) - max(box[1], item[1])
    if width <= 0 or height <= 0:
        return False
    return width * height >= 0.25 * (item[2] - item[0]) * (item[3] - item[1])
