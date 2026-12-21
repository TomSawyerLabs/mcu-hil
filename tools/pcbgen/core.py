"""Build a KiCad 10 board from a project's schematic: footprints, nets, outline and placement.

The input is KiCad's own netlist (`kicad-cli sch export netlist`), so the board matches the schematic the
way "Update PCB from Schematic" would. Footprints come from KiCad's libraries and the project's
fp-lib-table. Each part is either placed by a rule (a fixed position, pads on given points, or a
connector facing a board edge) or packed into a scratch area beside the board, grouped by sheet.

Coordinates: KiCad's (mm, y down, angles counter-clockwise as seen from the top). A bottom-side
footprint is stored mirrored about its x axis (y negated, angles negated), as KiCad's own flip does, and its
absolute geometry is position + rotate(angle, mirrored local).
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from schgen.core import stable_uuid
from schgen.sexpr import Sym, dumps, find, find_all, parse

KICAD_CLI = Path(os.environ.get("KICAD_CLI", r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"))
KICAD_FOOTPRINT_DIR = Path(os.environ.get(
    "KICAD10_FOOTPRINT_DIR", r"C:\Program Files\KiCad\10.0\share\kicad\footprints"))
ORIGIN = (100.0, 100.0)   # board top-left corner on the page
GAP = 1.0                 # courtyard gap between parts packed in the scratch area


class LayoutError(Exception):
    pass


def cli(*args: str) -> str:
    r = subprocess.run([str(KICAD_CLI), *args], capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise LayoutError(f"kicad-cli {' '.join(args)} failed ({r.returncode}):\n{r.stdout}{r.stderr}")
    return r.stdout


# ---------------------------------------------------------------- netlist

@dataclass
class Comp:
    ref: str
    value: str
    footprint: str
    fields: dict[str, str]
    path: str          # /sheet-uuid/.../symbol-uuid, the footprint's link to its symbol
    sheetname: str
    sheetfile: str
    dnp: bool
    exclude_from_bom: bool
    pads: dict[str, str] = field(default_factory=dict)   # pad number -> net


def read_netlist(sch: Path) -> dict[str, Comp]:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "net"
        cli("sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out), str(sch))
        t = parse(out.read_text(encoding="utf-8"))
    files = {find(s, "tstamps")[1]: find(find(s, "title_block"), "source")[1]
             for s in find_all(find(t, "design"), "sheet")}
    comps: dict[str, Comp] = {}
    for c in find_all(find(t, "components"), "comp"):
        ref = find(c, "ref")[1]
        fields = {}
        for f in find_all(find(c, "fields") or [], "field"):
            fields[find(f, "name")[1]] = f[2] if len(f) > 2 else ""
        props = {find(p, "name")[1] for p in find_all(c, "property")}
        sp = find(c, "sheetpath")
        stamps = find(sp, "tstamps")[1]
        fp = find(c, "footprint")[1] if find(c, "footprint") else ""
        if not fp:
            raise LayoutError(f"{ref} has no footprint")
        comps[ref] = Comp(ref, find(c, "value")[1], fp, fields, stamps + find(c, "tstamps")[1],
                          find(sp, "names")[1], files[stamps], "dnp" in props, "exclude_from_bom" in props)
    for n in find_all(find(t, "nets"), "net"):
        name = find(n, "name")[1]
        for node in find_all(n, "node"):
            comps[find(node, "ref")[1]].pads[find(node, "pin")[1]] = name
    return comps


# ---------------------------------------------------------------- footprints

def fp_lib_dirs(project_dir: Path) -> dict[str, Path]:
    dirs = {}
    table = project_dir / "fp-lib-table"
    if table.exists():
        for lib in find_all(parse(table.read_text(encoding="utf-8")), "lib"):
            uri = find(lib, "uri")[1].replace("${KIPRJMOD}", str(project_dir))
            dirs[find(lib, "name")[1]] = Path(uri).resolve()
    return dirs


def load_footprint(lib_id: str, project_libs: dict[str, Path]) -> list:
    nick, name = lib_id.split(":", 1)
    d = project_libs.get(nick, KICAD_FOOTPRINT_DIR / f"{nick}.pretty")
    path = d / f"{name}.kicad_mod"
    if not path.exists():
        raise LayoutError(f"footprint {lib_id} not found ({path})")
    t = parse(path.read_text(encoding="utf-8"))
    if t[0] != "footprint" or not find(t, "version") or int(find(t, "version")[1]) < 20240000:
        raise LayoutError(f"{path}: old footprint format; run kicad-cli fp upgrade on its library")
    return t


def flip_layer(name: str) -> str:
    if name.startswith("F."):
        return "B." + name[2:]
    if name.startswith("B."):
        return "F." + name[2:]
    return name


def rot(x: float, y: float, deg: float) -> tuple[float, float]:
    """KiCad rotation: counter-clockwise as seen on screen (y down)."""
    a = math.radians(deg)
    c, s = round(math.cos(a), 12), round(math.sin(a), 12)
    return x * c + y * s, -x * s + y * c


def _r(v: float) -> float:
    return round(v, 4)


@dataclass
class Placed:
    comp: Comp
    lib: list            # library footprint tree
    side: str = "F"      # F or B
    x: float = 0.0       # absolute
    y: float = 0.0
    angle: float = 0.0
    fixed: bool = False

    def local(self, x: float, y: float) -> tuple[float, float]:
        """Library coordinates -> absolute."""
        if self.side == "B":
            y = -y
        dx, dy = rot(x, y, self.angle)
        return self.x + dx, self.y + dy

    def points(self, layers: tuple[str, ...]) -> list[tuple[float, float]]:
        """Library-frame points of the graphics on these (front) layers; circles as their bounding box."""
        pts = []
        for g in self.lib[2:]:
            if not (isinstance(g, list) and g and str(g[0]).startswith("fp_")) or g[0] == "fp_text":
                continue
            lay = find(g, "layer")
            if not lay or lay[1] not in layers:
                continue
            if g[0] == "fp_circle":
                cx, cy = map(float, find(g, "center")[1:3])
                ex, ey = map(float, find(g, "end")[1:3])
                r = math.hypot(ex - cx, ey - cy)
                pts += [(cx - r, cy - r), (cx + r, cy + r)]
                continue
            for k in ("start", "mid", "end"):
                p = find(g, k)
                if p:
                    pts.append((float(p[1]), float(p[2])))
            if find(g, "pts"):
                pts += [(float(p[1]), float(p[2])) for p in find_all(find(g, "pts"), "xy")]
        return pts

    def pad_points(self) -> list[tuple[float, float]]:
        out = []
        for p in find_all(self.lib, "pad"):
            x, y = map(float, find(p, "at")[1:3])
            w, h = map(float, find(p, "size")[1:3])
            a = float(find(p, "at")[3]) if len(find(p, "at")) > 3 else 0.0
            for cx, cy in ((-w / 2, -h / 2), (w / 2, -h / 2), (-w / 2, h / 2), (w / 2, h / 2)):
                dx, dy = rot(cx, cy, a)
                out.append((x + dx, y + dy))
        return out

    def bbox(self, layers=("F.CrtYd",)) -> tuple[float, float, float, float]:
        """Absolute bounding box of the graphics on `layers` (courtyard by default; pads if none)."""
        pts = self.points(layers) or self.pad_points()
        xs, ys = zip(*(self.local(x, y) for x, y in pts))
        return min(xs), min(ys), max(xs), max(ys)

    def pad_xy(self, number: str) -> list[tuple[float, float]]:
        return [self.local(float(find(p, "at")[1]), float(find(p, "at")[2]))
                for p in find_all(self.lib, "pad") if p[1] == number]


def _mirror_xy(node: list, keys=("start", "mid", "end", "center", "at")) -> None:
    """Mirror about the x axis (negate y)."""
    for k in keys:
        for p in find_all(node, k):
            p[2] = _r(-float(p[2]))
    for pts in find_all(node, "pts"):
        for xy in find_all(pts, "xy"):
            xy[2] = _r(-float(xy[2]))
        for arc in find_all(pts, "arc"):
            _mirror_xy(arc)


def _flip_layers(node: list) -> None:
    for k in ("layer", "layers"):
        for n in find_all(node, k):
            n[1:] = [type(v)(flip_layer(v)) if isinstance(v, str) else v for v in n[1:]]


def _set_angle(at: list, local_angle: float, p: Placed) -> None:
    """Pads and texts store their absolute angle: footprint angle + their own (negated on the bottom)."""
    a = -local_angle if p.side == "B" else local_angle
    a = (p.angle + a) % 360
    del at[3:]
    if a:
        at.append(_r(a))


def _mirror_text(node: list) -> None:
    eff = find(node, "effects")
    if eff is None:
        return
    j = find(eff, "justify")
    if j is None:
        eff.append([Sym("justify"), Sym("mirror")])
    elif Sym("mirror") not in j:
        j.append(Sym("mirror"))


def _prop(name: str, value: str, x: float, y: float, layer: str, uid: str, hide: bool = True) -> list:
    node = [Sym("property"), name, value, [Sym("at"), x, y, 0], [Sym("layer"), layer]]
    if hide:
        node.append([Sym("hide"), Sym("yes")])
    node += [[Sym("uuid"), uid], [Sym("effects"), [Sym("font"), [Sym("size"), 1, 1], [Sym("thickness"), 0.15]]]]
    return node


def footprint_node(p: Placed, board: str) -> list:
    """The board footprint: library geometry transformed to p's side and angle, with nets and fields."""
    UUID_ITEMS = {"pad", "property", "zone", "group", "image", "dimension", "fp_line", "fp_arc", "fp_circle",
                  "fp_rect", "fp_poly", "fp_curve", "fp_text", "fp_text_box"}
    c = p.comp
    uid = lambda *k: stable_uuid(board, "fp", c.ref, *k)
    out = [Sym("footprint"), c.footprint, [Sym("layer"), "F.Cu"], [Sym("uuid"), uid()],
           [Sym("at"), _r(p.x), _r(p.y)] + ([_r(p.angle)] if p.angle else [])]
    body = []
    seen_props = set()
    for g in copy.deepcopy(p.lib[2:]):
        if not isinstance(g, list):
            continue
        head = g[0]
        if head in ("version", "generator", "generator_version", "layer", "tedit", "uuid", "at"):
            continue
        if head == "property":
            name = g[1]
            if name not in ("Reference", "Value", "Datasheet", "Description"):
                continue   # library-only fields (an EasyEDA "LCSC Part"); the schematic's fields follow
            g[2] = {"Reference": c.ref, "Value": c.value, "Datasheet": c.fields.get("Datasheet", ""),
                    "Description": c.fields.get("Description", "")}[name]
            seen_props.add(name)
        if head == "attr":
            g[:] = [Sym("attr")] + [a for a in g[1:] if a not in ("dnp", "exclude_from_bom")]
            if c.exclude_from_bom:
                g.append(Sym("exclude_from_bom"))
            if c.dnp:
                g.append(Sym("dnp"))
        if head == "pad":
            if c.pads.get(str(g[1])):
                g.insert(_after(g, ("uuid",)), [Sym("net"), c.pads[str(g[1])]])
        # Every item gets a uuid derived from its place in the footprint, so regenerating doesn't churn them.
        if head in UUID_ITEMS:
            g[:] = [x for x in g if not (isinstance(x, list) and x and x[0] == "uuid")]
            g.append([Sym("uuid"), uid(str(head), str(g[1]) if head in ("pad", "property") else "", str(len(body)))])
        body.append(g)
    pads_left = set(c.pads) - {str(g[1]) for g in body if g[0] == "pad"}
    if pads_left:
        raise LayoutError(f"{c.ref}: pins {sorted(pads_left)} have no pad in {c.footprint}")
    body.append(_prop("Footprint", c.footprint, 0, 0, "F.Fab", uid("prop", "Footprint")))
    for name, value in c.fields.items():
        if name in ("Footprint", "Datasheet", "Description"):
            continue
        body.append(_prop(name, value, 0, 0, "F.Fab", uid("prop", name)))
    for name in ("Datasheet", "Description"):
        if name not in seen_props:
            body.append(_prop(name, c.fields.get(name, ""), 0, 0, "F.Fab", uid("prop", name)))
    out += [[Sym("path"), c.path], [Sym("sheetname"), c.sheetname], [Sym("sheetfile"), c.sheetfile]]
    for g in body:
        _transform(g, p)
        out.append(g)
    if p.side == "B":
        out[2] = [Sym("layer"), "B.Cu"]
    return out


def _after(node: list, heads) -> int:
    """Index to insert before the first child list whose head is in `heads` (or at the end)."""
    for i, c in enumerate(node):
        if isinstance(c, list) and c and c[0] in heads:
            return i
    return len(node)


def _transform(g: list, p: Placed) -> None:
    head = g[0]
    bottom = p.side == "B"
    if head == "zone":   # footprint zones are stored in board coordinates
        for pts in find_all(find(g, "polygon") or [], "pts"):
            for xy in find_all(pts, "xy"):
                xy[1], xy[2] = map(_r, p.local(float(xy[1]), float(xy[2])))
        if bottom:
            _flip_layers(g)
        return
    if head in ("property", "fp_text"):
        at = find(g, "at")
        la = float(at[3]) if len(at) > 3 else 0.0
        if bottom:
            at[2] = _r(-float(at[2]))
            _flip_layers(g)
            _mirror_text(g)
        _set_angle(at, la, p)
        return
    if head == "pad":
        at = find(g, "at")
        la = float(at[3]) if len(at) > 3 else 0.0
        if bottom:
            at[2] = _r(-float(at[2]))
            _flip_layers(g)
            for k in ("chamfer", "rect_delta"):
                if find(g, k):
                    raise LayoutError(f"{p.comp.ref}: mirroring pads with {k} is not supported")
            d = find(g, "drill")
            if d and find(d, "offset"):
                raise LayoutError(f"{p.comp.ref}: mirroring pads with a drill offset is not supported")
            prims = find(g, "primitives")
            if prims:
                for prim in prims[1:]:
                    _mirror_xy(prim)
        _set_angle(at, la, p)
        return
    if head.startswith("fp_"):
        if bottom:
            _mirror_xy(g, ("start", "mid", "end", "center"))
            _flip_layers(g)
        return
    if head in ("descr", "tags", "attr", "model", "embedded_fonts", "duplicate_pad_numbers_are_jumpers",
                "net_tie_pad_groups", "solder_mask_margin", "solder_paste_margin", "clearance",
                "zone_connect", "private_layers", "sheetname", "sheetfile", "path", "embedded_files",
                "jumper_pad_groups", "solder_paste_margin_ratio", "thermal_width", "thermal_gap"):
        return
    raise LayoutError(f"{p.comp.ref}: don't know how to place a footprint item {head!r}")


# ---------------------------------------------------------------- board

# Starting design rules, within JLCPCB's standard 4-layer process (no extra-cost options): 0.09 mm
# track/space is their limit, 0.3 mm via drill the smallest without a surcharge, 0.3 mm copper to edge.
# The default class's 0.15 mm clearance fits 0.5 mm-pitch parts (MSOP, VSSOP pads are 0.15 mm apart).
RULES = {"min_clearance": 0.1, "min_track_width": 0.1, "min_via_diameter": 0.45,
         "min_through_hole_diameter": 0.3, "min_via_annular_width": 0.075, "min_copper_edge_clearance": 0.3,
         "min_hole_clearance": 0.25, "min_hole_to_hole": 0.25}
DEFAULT_CLASS = {"name": "Default", "clearance": 0.15, "track_width": 0.2, "via_diameter": 0.6,
                 "via_drill": 0.3, "diff_pair_width": 0.2, "diff_pair_gap": 0.15}


def add_rules(pro_path: Path) -> None:
    """Put the starting rules into the project file, keeping any already there."""
    pro = json.loads(pro_path.read_text(encoding="utf-8"))
    rules = pro.setdefault("board", {}).setdefault("design_settings", {}).setdefault("rules", {})
    for k, v in RULES.items():
        rules.setdefault(k, v)
    ns = pro.setdefault("net_settings", {"meta": {"version": 4}})
    classes = ns.setdefault("classes", [])
    if not any(c.get("name") == "Default" for c in classes):
        classes.insert(0, dict(DEFAULT_CLASS))
    pro_path.write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8", newline="\n")


_TEMPLATE = """(kicad_pcb (version 20240108) (generator "pcbgen") (generator_version "8.0")
  (general (thickness 1.6) (legacy_teardrops no))
  (paper "A3")
  (title_block (title "{title}") (company "TomSawyerLabs mcu-hil")
    (comment 1 "Initial layout from tools/pcbgen. Edit this board in KiCad; it is the source now."))
  (layers (0 "F.Cu" signal) (1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal)
    (32 "B.Adhes" user "B.Adhesive") (33 "F.Adhes" user "F.Adhesive") (34 "B.Paste" user) (35 "F.Paste" user)
    (36 "B.SilkS" user "B.Silkscreen") (37 "F.SilkS" user "F.Silkscreen") (38 "B.Mask" user) (39 "F.Mask" user)
    (40 "Dwgs.User" user "User.Drawings") (41 "Cmts.User" user "User.Comments") (42 "Eco1.User" user "User.Eco1")
    (43 "Eco2.User" user "User.Eco2") (44 "Edge.Cuts" user) (45 "Margin" user) (46 "B.CrtYd" user "B.Courtyard")
    (47 "F.CrtYd" user "F.Courtyard") (48 "B.Fab" user) (49 "F.Fab" user))
  (setup (pad_to_mask_clearance 0))
  (net 0 "")
)
"""


def _header(title: str) -> list:
    """An empty 4-layer board in KiCad 10's own format (written old-style, then upgraded by kicad-cli)."""
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "empty.kicad_pcb"
        f.write_text(_TEMPLATE.format(title=title), encoding="utf-8")
        cli("pcb", "upgrade", "--force", str(f))
        t = parse(f.read_text(encoding="utf-8"))
    return [c for c in t if not (isinstance(c, list) and c and c[0] == "embedded_fonts")]


class Board:
    def __init__(self, name: str, title: str, project_dir: Path, sch: Path):
        self.name, self.title, self.dir, self.sch = name, title, project_dir, sch
        self.comps = read_netlist(sch)
        libs = fp_lib_dirs(project_dir)
        self.parts = {r: Placed(c, load_footprint(c.footprint, libs)) for r, c in self.comps.items()}
        self.items: list[list] = []
        self.w = self.h = 0.0
        self.expect: dict[tuple[str, str], tuple[float, float]] = {}   # pads checked against KiCad's export

    # -- outline
    def outline(self, w: float, h: float, r: float = 0.0, top: tuple = ()) -> None:
        """Rounded rectangle. `top` is a notch in the top edge, left to right: (x, y) corners, or (x, y, r) for
        rounded ones (a router bit leaves at least R0.5 in an inside corner). Its first and last y are 0."""
        self.w, self.h = w, h
        x0, y0 = ORIGIN
        x1, y1 = x0 + w, y0 + h
        stroke = [Sym("stroke"), [Sym("width"), 0.05], [Sym("type"), Sym("default")]]
        lay = [Sym("layer"), "Edge.Cuts"]
        k = 0

        def uid():
            nonlocal k
            k += 1
            return [Sym("uuid"), stable_uuid(self.name, "edge", str(k))]
        if not r:
            self.items.append([Sym("gr_rect"), [Sym("start"), x0, y0], [Sym("end"), _r(x1), _r(y1)], stroke,
                               [Sym("fill"), Sym("no")], lay, uid()])
            return
        m = r * (1 - math.sqrt(0.5))
        lines, arcs, prev = [], [], (x0 + r, y0)
        pts = [(x0 + c[0], y0 + c[1], c[2] if len(c) > 2 else 0.0) for c in top]
        for i, (px, py, pr) in enumerate(pts):
            start = end = (px, py)
            if pr:   # fillet: its ends are pr along the edges to the neighbouring corners (right angles only)
                (ax, ay), (bx, by) = [((q[0] - px) / math.dist(q[:2], (px, py)), (q[1] - py) / math.dist(q[:2], (px, py)))
                                      for q in (pts[i - 1], pts[i + 1])]
                start, end = (px + pr * ax, py + pr * ay), (px + pr * bx, py + pr * by)
                k_mid = pr * (1 - math.sqrt(0.5))
                arcs.append((start, (px + k_mid * (ax + bx), py + k_mid * (ay + by)), end))
            lines.append((prev, start))
            prev = end
        lines.append((prev, (x1 - r, y0)))
        for a, b in (*lines, ((x1, y0 + r), (x1, y1 - r)),
                     ((x1 - r, y1), (x0 + r, y1)), ((x0, y1 - r), (x0, y0 + r))):
            self.items.append([Sym("gr_line"), [Sym("start"), *map(_r, a)], [Sym("end"), *map(_r, b)], stroke, lay,
                               uid()])
        for s, mid, e in (*arcs, ((x0, y0 + r), (x0 + m, y0 + m), (x0 + r, y0)),
                          ((x1 - r, y0), (x1 - m, y0 + m), (x1, y0 + r)),
                          ((x1, y1 - r), (x1 - m, y1 - m), (x1 - r, y1)),
                          ((x0 + r, y1), (x0 + m, y1 - m), (x0, y1 - r))):
            self.items.append([Sym("gr_arc"), [Sym("start"), *map(_r, s)], [Sym("mid"), *map(_r, mid)],
                               [Sym("end"), *map(_r, e)], stroke, lay, uid()])

    # -- placement rules (coordinates relative to the board's top-left corner)
    def _part(self, ref: str) -> Placed:
        if ref not in self.parts:
            raise LayoutError(f"{self.name}: no part {ref}")
        p = self.parts[ref]
        if p.fixed:
            raise LayoutError(f"{self.name}: {ref} placed twice")
        p.fixed = True
        return p

    def at(self, ref: str, side: str, x: float, y: float, angle: float = 0) -> None:
        p = self._part(ref)
        p.side, p.x, p.y, p.angle = side, ORIGIN[0] + x, ORIGIN[1] + y, angle

    def pads(self, ref: str, side: str, targets: dict[str, tuple[float, float]]) -> None:
        """Place so that the named pads land on the given points (finds the one angle that fits)."""
        p = self._part(ref)
        p.side = side
        tgt = {n: (ORIGIN[0] + x, ORIGIN[1] + y) for n, (x, y) in targets.items()}
        first = next(iter(tgt))
        for angle in (0, 90, 180, 270):
            p.x = p.y = 0.0
            p.angle = angle
            (fx, fy), = p.pad_xy(first)
            p.x, p.y = tgt[first][0] - fx, tgt[first][1] - fy
            if all(math.dist(p.pad_xy(n)[0], xy) < 0.005 for n, xy in tgt.items()):
                for n, xy in tgt.items():
                    self.expect[(ref, n)] = xy
                return
        raise LayoutError(f"{self.name}: no angle puts {ref}'s pads {list(targets)} on {list(targets.values())} "
                          f"from the {side} side (footprint geometry or numbering differs)")

    def edge(self, ref: str, side: str, front: tuple[int, int], edge: str, along: float,
             overhang: float = 0.0) -> None:
        """Connector whose `front` (a unit vector in library coordinates) faces out of `edge`.

        Its body (fab outline, or courtyard without one) front sits `overhang` mm beyond the edge, centred at `along` mm.
        """
        p = self._part(ref)
        p.side = side
        out = {"top": (0, -1), "bottom": (0, 1), "left": (-1, 0), "right": (1, 0)}[edge]
        fy = -front[1] if side == "B" else front[1]
        for angle in (0, 90, 180, 270):
            d = tuple(round(v) for v in rot(front[0], fy, angle))
            if d == out:
                p.angle = angle
                break
        p.x = p.y = 0.0
        x0, y0, x1, y1 = p.bbox(("F.Fab",) if p.points(("F.Fab",)) else ("F.CrtYd",))
        bx0, by0 = ORIGIN
        bx1, by1 = bx0 + self.w, by0 + self.h
        if edge in ("top", "bottom"):
            p.x = bx0 + along - (x0 + x1) / 2
            p.y = (by0 - overhang - y0) if edge == "top" else (by1 + overhang - y1)
        else:
            p.y = by0 + along - (y0 + y1) / 2
            p.x = (bx0 - overhang - x0) if edge == "left" else (bx1 + overhang - x1)

    # -- everything else
    def scratch(self, side: str, width: float = 70.0) -> None:
        """Pack every unplaced part beside the board (to its right), one block per sheet."""
        order = {k: i for i, k in enumerate(("U", "T", "Q", "Y", "L", "D", "SW", "JP", "J", "R", "C", "TP", "H"))}

        def key(p: Placed):
            stem = p.comp.ref.rstrip("0123456789")
            return order.get(stem, 99), int(p.comp.ref[len(stem):] or 0)
        groups: dict[str, list[Placed]] = {}
        for p in self.parts.values():
            if not p.fixed:
                groups.setdefault(p.comp.sheetname, []).append(p)
        x0 = ORIGIN[0] + self.w + 15
        y = ORIGIN[1]
        for sheet in [s for s in self._sheets() if s in groups]:
            parts = sorted(groups[sheet], key=key)
            title = sheet.strip("/") or "root"
            self.items.append([Sym("gr_text"), f"{title} (scratch: place me)", [Sym("at"), _r(x0), _r(y), 0],
                               [Sym("layer"), "Cmts.User"], [Sym("uuid"), stable_uuid(self.name, "label", sheet)],
                               [Sym("effects"), [Sym("font"), [Sym("size"), 1.5, 1.5], [Sym("thickness"), 0.2]],
                                [Sym("justify"), Sym("left"), Sym("bottom")]]])
            y += 1.5
            cx, row_h = x0, 0.0
            for p in parts:
                p.side, p.angle, p.x, p.y = side, 0.0, 0.0, 0.0
                bx0, by0, bx1, by1 = p.bbox(("F.CrtYd",))
                w, h = bx1 - bx0, by1 - by0
                if cx + w > x0 + width and cx > x0:
                    cx, y, row_h = x0, y + row_h + GAP, 0.0
                p.x, p.y = cx - bx0, y - by0
                cx += w + GAP
                row_h = max(row_h, h)
            y += row_h + 6

    def _sheets(self) -> list[str]:
        """Sheet names, in the order of their lowest-numbered part."""
        seen: list[str] = []
        for c in sorted(self.comps.values(), key=lambda c: _ref_key(c.ref)):
            if c.sheetname not in seen:
                seen.append(c.sheetname)
        return seen

    # -- output
    def write(self, path: Path) -> None:
        root = _header(self.title)
        root += [footprint_node(p, self.name) for _, p in sorted(self.parts.items())]
        root += self.items
        root.append([Sym("embedded_fonts"), Sym("no")])
        path.write_text(dumps(root) + "\n", encoding="utf-8", newline="\n")
        add_rules(path.with_suffix(".kicad_pro"))
        cli("pcb", "upgrade", "--force", str(path))   # KiCad re-reads and re-saves it: a parse check

    def check(self, path: Path) -> list[str]:
        """Compare every pad's position as KiCad computes it (IPC-D-356 export) with this layout's math."""
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "b.d356"
            cli("pcb", "export", "ipcd356", "-o", str(f), str(path))
            lines = f.read_text(encoding="utf-8").splitlines()
        got: dict[tuple[str, str], list[tuple[float, float]]] = {}
        for ln in lines:
            # IPC-D-356A fixed columns: net 3-16, reference 20-25, "-" and pad 26-30; units of 0.0001 inch
            m = re.match(r"^3[123]7.{17}(.{6})-(.{4}).*?X([+-]\d+)Y([+-]\d+)", ln)
            if m and m.group(1).strip() != "VIA":
                got.setdefault((m.group(1).strip(), m.group(2).strip()), []).append(
                    (int(m.group(3)) * 0.00254, -int(m.group(4)) * 0.00254))
        mine: dict[tuple[str, str], list[tuple[float, float]]] = {}
        for ref, p in self.parts.items():
            for pad in find_all(p.lib, "pad"):
                if p.comp.pads.get(str(pad[1])):
                    mine.setdefault((ref, str(pad[1])[:4]), []).append(
                        p.local(float(find(pad, "at")[1]), float(find(pad, "at")[2])))
        if not got:
            return ["IPC-D-356 export has no pads"]
        # The export's origin differs from the board's: align on one pad, then everything must agree.
        k0 = next(k for k in sorted(mine) if k in got and len(mine[k]) == 1 and len(got[k]) == 1)
        ox = got[k0][0][0] - mine[k0][0][0]
        oy = got[k0][0][1] - mine[k0][0][1]
        problems = []
        for k, pts in sorted(mine.items()):
            g = sorted((round(x - ox, 2), round(y - oy, 2)) for x, y in got.get(k, []))
            m = sorted((round(x, 2), round(y, 2)) for x, y in pts)
            if len(g) != len(m) or any(math.dist(a, b) > 0.02 for a, b in zip(g, m)):
                problems.append(f"{k}: KiCad has {g}, layout math has {m}")
        for (ref, n), xy in self.expect.items():
            if not any(math.dist(xy, q) < 0.02 for q in mine.get((ref, n[:4]), [])):
                problems.append(f"{ref} pad {n} is not at {xy}")
        return problems

    def overlaps(self) -> list[str]:
        """Courtyard overlaps between parts on the same side (a cheap pre-DRC check)."""
        boxes = [(r, p, p.bbox(("F.CrtYd",))) for r, p in self.parts.items()]
        out = []
        for i, (ra, pa, a) in enumerate(boxes):
            for rb, pb, b in boxes[i + 1:]:
                both_sides = _tht(pa) or _tht(pb)   # through-hole pins pass through the other side too
                if (pa.side == pb.side or both_sides) and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    out.append(f"{ra} and {rb} courtyards overlap")
        return out


def _tht(p: Placed) -> bool:
    return any(pad[2] in ("thru_hole", "np_thru_hole") for pad in find_all(p.lib, "pad"))


def _ref_key(ref: str) -> tuple:
    stem = ref.rstrip("0123456789")
    return stem, int(ref[len(stem):] or 0)
