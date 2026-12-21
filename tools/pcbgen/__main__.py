"""Initial PCB layouts for the mcu-hil v2 boards: python -m pcbgen [carrier|hat] [--overwrite] (run from tools/).

Writes hw/<board>/<project>.kicad_pcb from the schematic: the outline, the mounting holes and the parts
whose position is set by the outside world (module connectors, Pi header, edge connectors, button, LEDs).
Every other part waits in a scratch area to the right of the board, grouped by schematic sheet. Once the
board is edited in KiCad it is the source, so this refuses to replace an existing board unless told to.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core import Board, LayoutError

HW = Path(__file__).resolve().parents[2] / "hw"


def carrier() -> Board:
    """CM4/CM5 carrier: the module's own outline (40 x 55 mm), module on top, edge connectors underneath.

    The 4 mm module connectors leave 2.5 mm under the module: room for low parts there, and for pin ends.

    Module geometry from Raspberry Pi's CM4IO footprint "Raspberry-Pi-4-Compute-Module" (origin on a mounting
    hole, module 40 mm wide and 55 mm tall in that drawing): holes on a 33 x 48 mm grid 3.5 mm in from the edges;
    module pin 1 at (-2, -31.3), pin 2 at (1.08, -31.3), pin 99 at (-2, -11.7); pin 101 at (31.92, -31.3),
    pin 102 at (35, -31.3), pin 199 at (31.92, -11.7). J2's pins are numbered 1-100 for module pins 101-200.
    """
    b = Board("mcu-hil-carrier", "mcu-hil v2: CM4/CM5 carrier", HW / "carrier", HW / "carrier" / "mcu-hil-carrier.kicad_sch")
    # CM4/CM5 corners: R3 centred 3 mm in (CM5 STEP model). The notch is the RJ45's cutout, from its footprint
    # (Dwgs.User), with R0.5 inside corners for the router.
    b.outline(40, 55, r=3, top=((11.72, 0), (11.72, 7.86, 0.5), (13.905, 7.86), (13.905, 9.2, 0.5),
                                (26.095, 9.2, 0.5), (26.095, 7.86), (28.28, 7.86, 0.5), (28.28, 0)))
    ox, oy = 3.5, 51.5   # the footprint's origin (a mounting hole) on this board

    def cm(x: float, y: float) -> tuple[float, float]:
        return ox + x, oy + y
    for ref, xy in zip(("H1", "H2", "H3", "H4"), ((0, -48), (33, -48), (0, 0), (33, 0))):
        b.at(ref, "F", *cm(*xy))
    b.pads("J1", "F", {"1": cm(-2, -31.3), "2": cm(1.08, -31.3), "99": cm(-2, -11.7)})
    b.pads("J2", "F", {"1": cm(31.92, -31.3), "2": cm(35, -31.3), "99": cm(31.92, -11.7)})
    # Underneath: Ethernet and USB-C near their module pins (pins 3-19 and
    # 101-105, the top end of both connectors), microSD at the far edge.
    # RJ45 between the top mounting holes. Its drawing puts the board edge 3 mm behind its front.
    b.edge("J4", "B", front=(0, 1), edge="top", along=20, overhang=3)
    b.at("T1", "B", 20, 20.9, 90)                                # its transformer, chip side toward J1's Ethernet pins
    b.edge("J3", "B", front=(0, 1), edge="right", along=12.3)   # USB-C: power in and rpiboot, clear of J2
    # microSD: slot mouth 0.3 mm in from the bottom edge (copper clearance for its ground tabs). The footprint's
    # fab outline includes the ejected card, which reaches 5.4 mm past the mouth (1.4 mm when pushed in).
    b.edge("J5", "B", front=(0, 1), edge="bottom", along=20, overhang=5.1)
    b.at("U16", "F", 13.5, 42)                                   # eMMC under the module, by J1's SD pins and the slot
    b.at("SW1", "B", 4.6, 28)                                    # rpiboot button, left edge
    for i, ref in enumerate(("D6", "D7", "D8", "D4")):          # power, activity, status, DUT reset
        b.at(ref, "B", 1.6, 35 + 3.2 * i, 90)
    b.scratch("B")
    return b


def hat() -> Board:
    """Pi HAT+: 65 x 56.5 mm, 3 mm corners, M2.5 holes 3.5 mm in, header centred at (32.5, 3.5).

    Header pin 1 at (8.37, 4.77) on the inner row, even pins on the edge row (Raspberry Pi HAT+ spec; the v1
    board, reference/v1-import, has the same). The socket sits underneath, facing the Pi.
    """
    b = Board("mcu-hil-hat", "mcu-hil v2: Pi HAT", HW / "hat", HW / "hat" / "mcu-hil-hat.kicad_sch")
    b.outline(65, 56.5, r=3)
    for ref, xy in zip(("H1", "H2", "H3", "H4"), ((3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5))):
        b.at(ref, "F", *xy)
    b.pads("J1", "B", {"1": (8.37, 4.77), "2": (8.37, 2.23), "39": (56.63, 4.77)})
    b.edge("J2", "F", front=(0, 1), edge="right", along=28)     # USB-C loopback, facing the Pi's USB ports
    b.at("D6", "F", 63, 40, 90)                                  # status LED, right edge
    b.at("D4", "F", 63, 43.2, 90)                                # DUT reset LED
    b.scratch("F")
    return b


BOARDS = {"carrier": carrier, "hat": hat}


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m pcbgen", description=__doc__.splitlines()[0])
    ap.add_argument("boards", nargs="*", metavar="board", help=f"{', '.join(BOARDS)} (default: all)")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing .kicad_pcb (loses its edits)")
    args = ap.parse_args()
    unknown = set(args.boards) - set(BOARDS)
    if unknown:
        ap.error(f"unknown board(s): {', '.join(sorted(unknown))}")
    ok = True
    for name in args.boards or BOARDS:
        try:
            b = BOARDS[name]()
            path = b.dir / f"{b.name}.kicad_pcb"
            if path.exists() and not args.overwrite:
                raise LayoutError(f"{path} exists; it is hand-edited now (--overwrite replaces it)")
            problems = b.overlaps()
            if problems:
                raise LayoutError("placement overlaps:\n  " + "\n  ".join(problems))
            b.write(path)
            problems = b.check(path)
            if problems:
                raise LayoutError("pad positions disagree with KiCad's:\n  " + "\n  ".join(problems[:20]))
            fixed = sum(p.fixed for p in b.parts.values())
            print(f"wrote {path}: {len(b.parts)} footprints, {fixed} placed, {len(b.parts) - fixed} in scratch")
        except LayoutError as e:
            ok = False
            print(f"{name}: {e}", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
