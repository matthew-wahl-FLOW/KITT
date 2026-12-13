"""KITT LINK's BMS-style System view, the model side (design: docs/kitt-link-bms.md). One picture of
KITT's system with filters, replacing the separate System and Wiring drawings: layer (power, logic,
both), systems, kinds, live status, focus on an area, find. Hidden neighbours are never cut silently:
a link to something filtered out ends in a grey "-> name (hidden)" stub.

One model, no second one:
- devices and links: link_system.load_system() (hardware/wiring/kitt-system.toml);
- what each device is made of (kind, stage, pins): the inventory, kitt_inventory.load();
- equipment tag, system and area per unit: Equipment Tags' read-only lookup kitt_tags.tag_rows() and
  areas(), once it is on main. Until then every device is Unassigned (its own chip, never hidden);
- live state: link_system.live_health() / device_health(), passed in by the window.

VIEW ONLY. Pure functions over loaded data: no GTK, no device, no file written. It never imports
Cirkitt Designer's editing or test modules.

Python 3.11 compatible. Standard library only.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from services.pi_services import link_system as ls

LAYERS = ("both", "power", "logic")
LAYER_LINKS = {"both": ("power", "logic"), "power": ("power",), "logic": ("logic",)}
UNASSIGNED = "unassigned"
# The Systems chips: Equipment Tags' system ids (shared names), then Unassigned.
SYSTEMS: Tuple[Tuple[str, str], ...] = (
    ("track-control", "Track control"), ("delivery", "Delivery & ordering"), ("sensors", "Sensors"),
    ("lights", "Lights"), ("power", "Power"), ("controllers", "Controllers"), (UNASSIGNED, "Unassigned"))
# The Kind chips, from the inventory's kinds (kitt_inventory.KINDS), or the device's own kind.
KINDS: Tuple[Tuple[str, str], ...] = (
    ("boards", "Boards"), ("sensors", "Sensors"), ("lights", "Lights"), ("actuators", "Actuators"),
    ("power", "Power"), ("track", "Track"))
_INVENTORY_KIND = {"board": "boards", "controller": "boards", "sensor": "sensors", "light": "lights",
                   "servo": "actuators", "actuator": "actuators", "power": "power"}
_DEVICE_KIND = {"power": "power", "controller": "boards", "track": "track", "sensor": "sensors"}
STATUSES = (ls.FAULT, ls.STALE, ls.WAITING, ls.PLACEHOLDER, ls.OK, ls.UNWATCHED)

NEIGHBOUR_OPACITY = "0.55"
STUB_LEN = 46.0
MARGIN = 24
LABEL_CHAR = 5.6         # rough width of one 10 px character, for cropping the view box


@dataclass(frozen=True)
class Unit:
    """One physical unit a device is made of: an inventory item, with its tag, system and area when
    Equipment Tags has them."""

    item: str
    title: str
    kind: str = ""
    stage: str = ""
    tag: str = ""
    system: str = ""
    area: str = ""


@dataclass
class Groups:
    """The join: kitt-system device -> its units, and their systems, areas and kinds."""

    units: Dict[str, List[Unit]] = field(default_factory=dict)   # device id -> units
    area_titles: Dict[str, str] = field(default_factory=dict)
    note: str = ""          # why grouping is missing or partial ("" when the tags are loaded)

    def units_of(self, device: str) -> List[Unit]:
        return self.units.get(device, [])

    def systems_of(self, device: str) -> Set[str]:
        found = {u.system for u in self.units_of(device) if u.system}
        return found or {UNASSIGNED}

    def areas_of(self, device: str) -> Set[str]:
        return {u.area for u in self.units_of(device) if u.area}

    def kinds_of(self, system: ls.System, device: str) -> Set[str]:
        found = {_INVENTORY_KIND[u.kind] for u in self.units_of(device) if u.kind in _INVENTORY_KIND}
        if found:
            return found
        dev = system.devices[device]
        if dev.kind == "output":                      # turnout motors, lamps
            return {"lights"} if "light" in dev.title.lower() or "lamp" in dev.title.lower() else {"actuators"}
        return {_DEVICE_KIND[dev.kind]} if dev.kind in _DEVICE_KIND else set()

    def area_title(self, area: str) -> str:
        title = self.area_titles.get(area, "")
        return f"{title} ({area})" if title else area

    def tags_of(self, device: str) -> List[str]:
        return [u.tag for u in self.units_of(device) if u.tag]


def device_of(system: ls.System, item) -> str:
    """The kitt-system device an inventory item belongs to: its ``device``, or its ``place`` when that
    place is a system device ("" when neither)."""
    device = getattr(item, "device", "") or ""
    if device in system.devices:
        return device
    place = getattr(item, "place", "") or ""
    return place if place in system.devices else ""


def join(system: ls.System, items: Iterable = (), tag_rows: Iterable[Mapping] = (),
         area_titles: Optional[Mapping[str, str]] = None, note: str = "") -> Groups:
    """Build the join from inventory items (kitt_inventory.Item) and Equipment Tags' tag rows (plain dicts
    with tag, item, title, kind, system, area, place, device, retired). One unit per tag (a counted group
    has one tag per unit), and one per inventory item that has no tag yet. A retired tag is left out."""
    groups = Groups(area_titles=dict(area_titles or {}), note=note)
    items = list(items)
    by_id = {item.id: item for item in items}
    tagged: Set[str] = set()

    def add(device: str, unit: Unit) -> None:
        if device:
            groups.units.setdefault(device, []).append(unit)

    for row in tag_rows:
        if row.get("retired"):
            continue
        ident = str(row.get("item") or "")
        item = by_id.get(ident)
        tagged.add(ident)
        unit = Unit(ident, item.title if item else str(row.get("title") or ident),
                    item.kind if item else str(row.get("kind") or ""), item.stage if item else "",
                    str(row.get("tag") or ""), str(row.get("system") or ""), str(row.get("area") or ""))
        add(device_of(system, item) if item else device_of(system, _Row(row)), unit)
    for item in items:
        if item.id not in tagged:
            add(device_of(system, item), Unit(item.id, item.title, item.kind, item.stage))
    return groups


class _Row:
    def __init__(self, row: Mapping) -> None:
        self.device = str(row.get("device") or "")
        self.place = str(row.get("place") or "")


def load_groups(system: ls.System) -> Groups:
    """The join from the files on disk. Never raises: a missing or broken inventory or tag registry
    leaves the devices Unassigned and says why in ``note``."""
    notes: List[str] = []
    items: List = []
    try:
        from services.pi_services import kitt_inventory as ki
        items = list(ki.load().items)
    except (ImportError, OSError, ValueError) as exc:
        notes.append(f"inventory not read ({exc})")
    rows: List[Mapping] = []
    titles: Dict[str, str] = {}
    try:
        import services.pi_services.kitt_tags as tags            # Equipment Tags' read-only lookup
        rows = list(tags.tag_rows())
        titles = dict(tags.areas())
    except ModuleNotFoundError as exc:
        if exc.name not in ("services.pi_services.kitt_tags", None):
            notes.append(f"equipment tags not read ({exc}): every device is Unassigned")
        else:
            notes.append("equipment tags not on this version yet: every device is Unassigned")
    except (ImportError, AttributeError, OSError, ValueError, KeyError, TypeError) as exc:
        notes.append(f"equipment tags not read ({exc}): every device is Unassigned")
    return join(system, items, rows, titles, "; ".join(notes))


# -- filters ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Filters:
    """What the toolbar asks for. An empty set means "all"."""

    layer: str = "both"
    systems: FrozenSet[str] = frozenset()
    kinds: FrozenSet[str] = frozenset()
    statuses: FrozenSet[str] = frozenset()
    focus: str = ""                       # an area id; "" = the whole layout
    find: str = ""

    @property
    def active_narrowing(self) -> bool:
        """Any filter that chooses devices (not the layer)."""
        return bool(self.systems or self.kinds or self.statuses or self.focus or self.find.strip())

    @property
    def narrowed(self) -> bool:
        """Systems, focus or find narrow the view: their items' neighbours are drawn one step out."""
        return bool(self.systems or self.focus or self.find.strip())


@dataclass
class View:
    core: List[str]                                   # devices the filters chose
    neighbours: List[str]                             # one step out
    links: List[ls.Link]                              # drawn whole
    stubs: List[Tuple[ls.Link, str, str]]             # (link, chosen end, hidden end): only from core devices
    total_devices: int
    total_links: int
    more: Dict[str, int] = field(default_factory=dict)   # neighbour -> its links to hidden devices (not drawn)
    kept: List[str] = field(default_factory=list)        # placeholders shown although they don't match

    @property
    def shown(self) -> List[str]:
        return self.core + self.neighbours + self.kept

    def summary(self, filters: Filters, groups: Groups) -> str:
        parts = [groups.area_title(filters.focus) if filters.focus else "Whole layout"]
        if filters.systems:
            names = dict(SYSTEMS)
            parts.append("Systems: " + ", ".join(names.get(s, s) for s in sorted(filters.systems))
                         + " (+ one step out)")
        shown = f"Showing {len(self.shown)} of {self.total_devices} devices, {len(self.links)} of {self.total_links} links"
        if self.stubs:
            shown += f" (+{len(self.stubs)} to hidden devices)"
        parts.append(shown)
        parts.append(f"Layer: {filters.layer.title()}")
        if not self.core and filters.active_narrowing:
            parts.append("Nothing matches these filters")
        if self.kept:
            n = len(self.kept)
            parts.append(f"{n} placeholder{'s' if n != 1 else ''} kept: not known yet, never hidden")
        text = " · ".join(parts)
        if groups.note and (filters.systems or filters.focus):
            text += f" · Systems and areas can't narrow this yet: {groups.note}"
        return text


def _state(system: ls.System, health: Optional[Mapping[str, ls.Health]], device: str) -> str:
    if system.devices[device].status == ls.PLACEHOLDER:
        return ls.PLACEHOLDER
    if health is not None and device in health:
        return health[device].health
    return ls.UNWATCHED


def _found(system: ls.System, groups: Groups, device: str, text: str) -> bool:
    text = text.strip().lower()
    dev = system.devices[device]
    hay = [dev.id, dev.title] + [u.tag for u in groups.units_of(device)] + [u.title for u in groups.units_of(device)]
    return any(text in h.lower() for h in hay if h)


def view(system: ls.System, groups: Groups, filters: Filters,
         health: Optional[Mapping[str, ls.Health]] = None) -> View:
    """Which devices, links and stubs the filters show."""
    if filters.layer not in LAYERS:
        raise ValueError(f"layer must be one of {LAYERS}")
    core: List[str] = []
    kept: List[str] = []
    for device in system.devices:
        if filters.statuses and _state(system, health, device) not in filters.statuses:
            continue
        if filters.systems and not (groups.systems_of(device) & filters.systems):
            pass
        elif filters.kinds and not (groups.kinds_of(system, device) & filters.kinds):
            pass
        elif filters.focus and filters.focus not in groups.areas_of(device):
            pass
        elif filters.find.strip() and not _found(system, groups, device, filters.find):
            pass
        else:
            core.append(device)
            continue
        # Never hide the unknown: a PLACEHOLDER that doesn't match stays shown in every filter but Status
        # (which can ask for it). It adds no neighbours and no stubs of its own.
        if system.devices[device].status == ls.PLACEHOLDER:
            kept.append(device)
    kinds = LAYER_LINKS[filters.layer]
    considered = [link for link in system.links if link.kind in kinds]
    chosen = set(core)
    neighbours: List[str] = []
    if filters.narrowed:
        for link in considered:
            for a, b in ((link.src, link.dst), (link.dst, link.src)):
                if a in chosen and b not in chosen and b not in neighbours:
                    neighbours.append(b)
    kept = [d for d in kept if d not in set(neighbours)]
    shown = chosen | set(neighbours) | set(kept)
    links, stubs = [], []
    more: Dict[str, int] = {}
    for link in considered:
        a, b = link.src in shown, link.dst in shown
        if a and b:
            links.append(link)
        elif a or b:
            here, hidden = (link.src, link.dst) if a else (link.dst, link.src)
            if here in chosen:
                stubs.append((link, here, hidden))
            else:                                  # a neighbour's or kept placeholder's: counted, not drawn
                more[here] = more.get(here, 0) + 1
    neighbours = [d for d in system.devices if d in set(neighbours)]       # file order
    kept = [d for d in system.devices if d in set(kept)]                    # file order
    return View(core, neighbours, links, stubs, len(system.devices), len(considered), more, kept)


# -- the selected item's panel --------------------------------------------------------------------

def details(system: ls.System, groups: Groups, device: str, health: Optional[ls.Health],
            filters: Optional[Filters] = None) -> List[Tuple[str, str]]:
    """(style, text) lines for the panel: link_system.details plus tag, system, area and the units."""
    base = ls.details(system, device, health)
    names = dict(SYSTEMS)
    units = groups.units_of(device)
    extra: List[Tuple[str, str]] = []
    tags = groups.tags_of(device)
    extra.append(("label", "TAG"))
    extra.append(("", ", ".join(tags) if tags else "none yet (Equipment Tags)"))
    extra.append(("label", "SYSTEM"))
    extra.append(("", ", ".join(names.get(s, s) for s in sorted(groups.systems_of(device)))))
    areas = sorted(groups.areas_of(device))
    extra.append(("label", "AREA"))
    extra.append(("", ", ".join(groups.area_title(a) for a in areas) if areas else "not assigned"))
    if units:
        extra.append(("label", f"UNITS ({len(units)})"))
        for u in units:
            bits = [u.title]
            if u.tag:
                bits.append(u.tag)
            if u.stage:
                bits.append(u.stage)
            if filters is not None and filters.focus and u.area == filters.focus:
                bits.append("here")
            extra.append(("", " · ".join(bits)))
    return base[:1] + extra + base[1:]


def units_here(groups: Groups, device: str, area: str) -> str:
    """ "1 of 5 units here (det_b3)" when a focused device is only partly in the area, else ""."""
    units = groups.units_of(device)
    here = [u.item for u in units if u.area == area]
    if not area or not here or len(here) == len(units):
        return ""
    return f"{len(here)} of {len(units)} units here ({', '.join(here)})"


# -- the wire schedule ----------------------------------------------------------------------------

def numbers(system: ls.System) -> Dict[int, str]:
    """Each link's wire number, stable whatever the filters: P1... for power, L1... for logic (as the
    Wiring drawings numbered them). Keyed by id(link)."""
    out: Dict[int, str] = {}
    for mode in ("power", "logic"):
        for number, link in ls.wire_numbers(system, mode):
            out[id(link)] = number
    return out


def schedule_rows(system: ls.System, v: View, selected: Optional[str] = None
                  ) -> List[Tuple[str, str, str, str, str, bool, bool]]:
    """(number, from, to, what, status, placeholder, bold) for every link drawn or stubbed, power first."""
    nums = numbers(system)
    rows = []
    for link in sorted(v.links + [s[0] for s in v.stubs], key=lambda l: (l.kind != "power", nums[id(l)][1:].zfill(4))):
        placeholder = link.status == ls.PLACEHOLDER
        hidden = [s for s in v.stubs if s[0] is link]
        what = link.label + (f" (to {system.devices[hidden[0][2]].title}, hidden)" if hidden else "")
        rows.append((nums[id(link)], system.devices[link.src].title, system.devices[link.dst].title, what,
                     "PLACEHOLDER" if placeholder else "from notes, not checked", placeholder,
                     selected is not None and selected in (link.src, link.dst)))
    return rows


# -- drawing ------------------------------------------------------------------------------------

def _esc(text: str) -> str:
    return html.escape(text, quote=True)


def _cut(points: Sequence[Tuple[float, float]], length: float) -> List[Tuple[float, float]]:
    """The first ``length`` units of a polyline."""
    out = [points[0]]
    left = length
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        seg = abs(bx - ax) + abs(by - ay)
        if seg >= left:
            f = left / seg if seg else 0.0
            out.append((ax + (bx - ax) * f, ay + (by - ay) * f))
            return out
        out.append((bx, by))
        left -= seg
    return out


def render_svg(system: ls.System, groups: Groups, filters: Filters, v: View,
               health: Optional[Mapping[str, ls.Health]] = None, live: Optional[Mapping[str, ls.Health]] = None,
               selected: Optional[str] = None) -> str:
    """The drawing: shown devices and links, neighbours one step out faded, stubs to hidden devices.
    The view box is cropped to what is shown, so a focus zooms in."""
    live = live or {}
    shown = set(v.shown)
    boxes = [system.devices[d] for d in v.shown]
    stub_paths = []
    labelled: Set[Tuple[str, str]] = set()
    for link, here, hidden in v.stubs:
        points = ls.route(system, link)
        if here == link.dst:
            points = list(reversed(points))
        stub = _cut(points, STUB_LEN)
        label = ""
        if (here, hidden) not in labelled:         # power and logic to the same device: one label
            labelled.add((here, hidden))
            label = f"→ {system.devices[hidden].title} (hidden)"
        stub_paths.append((link, here, hidden, points[0], stub, label))
    xs: List[float] = []
    ys: List[float] = []
    for d in boxes:
        xs += [d.x, d.x + d.w]
        ys += [d.y, d.y + d.h]
    if "power" in LAYER_LINKS[filters.layer]:
        xs += [system.devices[d].x + system.devices[d].w + 60 for d in no_power(system, v.core)]
    for _link, _here, _hidden, start, stub, label in stub_paths:
        ex, ey = stub[-1]
        width = len(label) * LABEL_CHAR
        xs += [ex, ex - width - 4 if ex < start[0] else ex + width + 4]
        ys += [ey - 14, ey]
    if xs:
        x0, y0, x1, y1 = min(xs) - MARGIN, min(ys) - MARGIN, max(xs) + MARGIN, max(ys) + MARGIN
    else:
        x0, y0, x1, y1 = 0, 0, system.width, system.height
    w, h = x1 - x0, y1 - y0
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0:.0f} {y0:.0f} {w:.0f} {h:.0f}" '
           f'width="{w:.0f}" height="{h:.0f}" font-family="D-DIN, DejaVu Sans, sans-serif">',
           f'<rect x="{x0:.0f}" y="{y0:.0f}" width="{w:.0f}" height="{h:.0f}" fill="#FFFFFF"/>']
    if not boxes:
        out.append(f'<text x="{x0 + 20:.0f}" y="{y0 + 40:.0f}" font-size="14" fill="{ls.DIM}">'
                   f'Nothing matches these filters.</text>')

    def colour_of(link: ls.Link) -> Tuple[str, str]:
        if link.status == ls.PLACEHOLDER:
            base = ls.POWER_RED if link.kind == "power" else ls.LOGIC_BLUE
            return base, ' stroke-dasharray="7 5"'
        return (ls.POWER_RED if link.kind == "power" else ls.LOGIC_BLUE), ""

    for link in v.links:
        colour, dash = colour_of(link)
        points = ls.route(system, link)
        path = " ".join(f"{x:.0f},{y:.0f}" for x, y in points)
        out.append(f'<polyline points="{path}" fill="none" stroke="{colour}" stroke-width="2.5"{dash} '
                   f'data-link="{_esc(link.src)}-{_esc(link.dst)}-{link.kind}"/>')
    for link, here, hidden, start, stub, label in stub_paths:
        colour, dash = colour_of(link)
        path = " ".join(f"{x:.0f},{y:.0f}" for x, y in stub)
        ex, ey = stub[-1]
        out.append(f'<polyline points="{path}" fill="none" stroke="{colour}" stroke-width="2"{dash} '
                   f'data-stub="{_esc(here)}-{_esc(hidden)}-{link.kind}"/>')
        if label:
            anchor = "end" if ex < start[0] else "start"
            dx = -4 if anchor == "end" else 4
            out.append(f'<text x="{ex + dx:.0f}" y="{ey - 4:.0f}" font-size="10" fill="{ls.DIM}" '
                       f'text-anchor="{anchor}" data-hidden="{_esc(hidden)}">{_esc(label)}</text>')
    if "power" in LAYER_LINKS[filters.layer]:       # no power link recorded: say so, never guess one
        for device in no_power(system, v.core):
            d = system.devices[device]
            y = d.y + d.h // 2
            out.append(f'<polyline points="{d.x + d.w},{y} {d.x + d.w + 30},{y}" fill="none" '
                       f'stroke="{ls.POWER_RED}" stroke-width="2" stroke-dasharray="7 5" data-nopower="{_esc(device)}"/>')
            out.append(f'<text x="{d.x + d.w + 4}" y="{y - 5}" font-size="10" fill="{ls.POWER_RED}">power ?</text>')
    neighbours = set(v.neighbours)
    for device in system.devices.values():
        if device.id not in shown:
            continue
        state = _state(system, health, device.id)
        fill, stroke = ls.FILLS[state], ls.EDGES[state]
        dash = ' stroke-dasharray="7 5"' if device.status == ls.PLACEHOLDER else ""
        width = 4 if device.id == selected else 2
        stroke = "#0000DD" if device.id == selected else stroke
        faded = f' opacity="{NEIGHBOUR_OPACITY}"' if device.id in neighbours else ""
        out.append(f'<g data-device="{_esc(device.id)}"{faded}>')
        out.append(f'<rect x="{device.x}" y="{device.y}" width="{device.w}" height="{device.h}" rx="6" '
                   f'fill="{fill}" stroke="{stroke}" stroke-width="{width}"{dash}/>')
        title_colour = ls.PLACEHOLDER_GREY if device.status == ls.PLACEHOLDER else ls.INK
        out.append(f'<text x="{device.x + 8}" y="{device.y + 17}" font-size="13" font-weight="bold" '
                   f'fill="{title_colour}">{_esc(device.title)}</text>')
        if device.id in neighbours:
            n = v.more.get(device.id, 0)
            second = "one step out" + (f" · {n} more hidden" if n else "")
        elif device.status == ls.PLACEHOLDER:
            n = v.more.get(device.id, 0)                # a kept placeholder's links to hidden devices: counted
            second = "PLACEHOLDER" + (f" · {n} more hidden" if n else f" · {device.spec}" if device.spec else "")
        elif health is not None and device.id in health and health[device.id].text:
            second = health[device.id].text
        else:
            second = device.spec
        part = units_here(groups, device.id, filters.focus)
        if part:
            second = part
        colour = ls.EDGES[state] if device.status != ls.PLACEHOLDER and device.id not in neighbours else ls.DIM
        out.append(f'<text x="{device.x + 8}" y="{device.y + 34}" font-size="11" fill="{colour}">'
                   f'{_esc(_fit(second, device.w))}</text>')
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out)


def no_power(system: ls.System, devices: Iterable[str]) -> List[str]:
    """The devices with no power link at all in kitt-system.toml (their supply is not recorded)."""
    powered = {d for link in system.links if link.kind == "power" for d in (link.src, link.dst)}
    return [d for d in devices if d not in powered]


def _fit(text: str, width: int, size: int = 11) -> str:
    most = max(4, int((width - 14) / (size * 0.55)))
    return text if len(text) <= most else text[: most - 1] + "…"


def hit(system: ls.System, v: View, x: float, y: float) -> Optional[str]:
    """The shown device at (x, y) in drawing units, or None."""
    shown = set(v.shown)
    for device in system.devices.values():
        if device.id in shown and device.x <= x <= device.x + device.w and device.y <= y <= device.y + device.h:
            return device.id
    return None
