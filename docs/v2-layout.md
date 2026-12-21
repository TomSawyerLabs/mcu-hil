# v2 layout

Initial layouts for both boards: `hw/carrier/mcu-hil-carrier.kicad_pcb` and `hw/hat/mcu-hil-hat.kicad_pcb`.
The HAT is paused (2026-12-20) while the carrier is finished.
They hold the outline, the mounting holes and the parts whose position the outside world fixes. Every other part
waits in a scratch area to the right of the board (layer `User.Comments` labels name each sheet's block),
already on the side it will go on. Nothing is routed yet.

They were made by [`tools/pcbgen`](../tools/pcbgen/__main__.py) from KiCad's own netlist of the schematic, so they
match the schematic the way "Update PCB from Schematic" would. From here the boards are edited in KiCad; to bring
schematic changes in, use Update PCB from Schematic (F8).

On SharedCopper (private, sign-in needed), board and schematic together, uploaded from `9cc62fd` on 2026-12-10:
[carrier](https://app.sharedcopper.com/cameron/mcu-hil-carrier), [HAT](https://app.sharedcopper.com/cameron/mcu-hil-hat).
SharedCopper mirrors each project to its own private
GitHub repo (daily and after each named version): [mcu-hil-carrier-kicad](https://github.com/cinderblock/mcu-hil-carrier-kicad),
[mcu-hil-hat-kicad](https://github.com/cinderblock/mcu-hil-hat-kicad). Edits made there do not flow back into this repo.

Checks on the generated boards (kicad-cli 10.0.8, 2026-12-04):

- DRC with schematic parity: no parity problems, no errors except the unrouted connections. The only warnings are
  silkscreen ones (reference text near the edges).
- Every pad's position as KiCad computes it (IPC-D-356 export) matches the generator's placement math.

## Carrier (CM4/CM5)

- **Outline:** 40 × 55 mm, the module's own outline, drawn portrait as in Raspberry Pi's CM4IO footprint. 3 mm
  corner radius, centred 3 mm in from each edge, as in Raspberry Pi's CM5 3D model
  ([CM5 design files](https://rpltd.co/cm5-design-files); the datasheet drawings show the rounding but give no radius).
- **Module side (top):** only the two DF40C connectors and the four M2.5 holes. Both are placed from Raspberry Pi's
  CM4IO footprint (`Raspberry-Pi-4-Compute-Module`): holes on a 33 × 48 mm grid, 3.5 mm in from the edges; module pin
  1 at (−2, −31.3) and pin 101 at (31.92, −31.3) from the bottom-left hole. J1 is module pins 1–100, J2 is 101–200
  (numbered 1–100). The generator solved each connector's angle from three pads, so the footprint's pin 1 matches
  the module's (this settles the DF40 orientation check).
- **Underside:** everything else, since the 1.5 mm stack leaves no room under the module.
  - RJ45 (J4) on the top edge between the holes, next to the Ethernet pins (module pins 3–19).
  - USB-C (J3) on the right edge, above J2 so its shell pins clear J2's pads (USB is module pins 103/105).
  - microSD (J5) on the bottom edge, slot mouth 0.3 mm in from it (copper-to-edge clearance); a card sticks out 1.1 mm when in, 5.1 mm when
    ejected.
  - rpiboot button (SW1) and the four LEDs (power, activity, status, DUT reset) on the left edge.
- **To check in the fit check:** the RJ45's and USB-C shell's through-hole pins come out on the module side, under
  the module, with 1.5 mm of stack height.

## HAT

- **Outline:** 65 × 56.5 mm with 3 mm corners and M2.5 holes 3.5 mm in (Raspberry Pi HAT+ spec). No camera or
  display slots.
- **Header (J1):** 2 × 20 socket on the underside, facing the Pi, centred at (32.5, 3.5): pin 1 at (8.37, 4.77) on
  the inner row, as on v1 (`reference/v1-import/v1.kicad_pcb`).
- **USB-C (J2):** right edge, toward the Pi's USB ports, for the loopback cable.
- **LEDs:** status (D6) and DUT reset (D4) on the right edge.
- Everything else goes on top.

## Design rules

The starting rules are in each `.kicad_pro`, within JLCPCB's standard 4-layer process (no extra-cost options):

- Minimums: 0.1 mm clearance and track, 0.3 mm via drill, 0.45 mm via, 0.3 mm copper to the board edge.
- Default net class: 0.15 mm clearance (the gap between 0.5 mm-pitch MSOP/VSSOP pads), 0.2 mm track, 0.6/0.3 mm
  vias.

The boards are 4-layer.
