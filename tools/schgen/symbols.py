"""Project symbols for parts that KiCad's standard libraries lack.

Pin tables come from the manufacturers' datasheets (checked 2026-11-13):
- TXU0304 (TI SCES919, table 6-1, PW package) and TXU0202 (TI, table 6-1, DCU package).
- TCA6416A (TI SCPS194F, figure 5-2, RTW package).
- TS3USB221A (TI, table 4-1, RSE package).
- SN74LVC1G66 (TI, DBV package: 1 A, 2 B, 3 GND, 4 C, 5 VCC).
- RJ45-5034-8P (JXTCONN drawing), HX5008NL (Pulse PS-0118.001-D) and the 153-ball eMMC (Samsung KLM8G1GETF-B041,
  table 2), checked 2026-12-20.
- Raspberry Pi CM4/CM5 connectors: hw/lib/cm4-cm5-pins.csv, from the CM4 and CM5 datasheets' pinout tables.
"""

from __future__ import annotations

import csv
from pathlib import Path

from .symbuilder import make_symbol, write_library

LIB = "mcu-hil"
P, I, O, B, PW, PO, NCT = "passive", "input", "output", "bidirectional", "power_in", "power_out", "no_connect"


def txu0304():
    return make_symbol(
        "TXU0304", "U",
        left=[("1", "VCCA", PW), ("8", "OE", I), None, ("2", "A1", I), ("3", "A2", I), ("4", "A3", I),
              ("5", "A4", O), None, ("6", "NC", NCT), ("9", "NC", NCT)],
        right=[("14", "VCCB", PW), None, None, ("13", "B1", O), ("12", "B2", O), ("11", "B3", O),
               ("10", "B4", I), None, None, ("7", "GND", PW)],
        footprint="Package_SO:TSSOP-14_4.4x5mm_P0.65mm",
        datasheet="https://www.ti.com/lit/ds/symlink/txu0304.pdf",
        description="4-bit fixed-direction level translator, 3 A->B and 1 B->A, OE active high, Ioff",
        keywords="level translator")


def txu0202():
    return make_symbol(
        "TXU0202", "U",
        left=[("3", "VCCA", PW), ("6", "OE", I), None, ("5", "A1", I), ("4", "A2", O)],
        right=[("7", "VCCB", PW), None, None, ("8", "B1", O), ("1", "B2", I), None, ("2", "GND", PW)],
        footprint="Package_SO:VSSOP-8_2.3x2mm_P0.5mm",
        datasheet="https://www.ti.com/lit/ds/symlink/txu0202.pdf",
        description="2-bit fixed-direction level translator, 1 A->B and 1 B->A, OE active high, Ioff",
        keywords="level translator")


def tca6416a_rtw():
    ports0 = [(str(1 + i), f"P0{i}", B) for i in range(8)]
    ports1 = [(str(10 + i), f"P1{i}", B) for i in range(8)]
    return make_symbol(
        "TCA6416A_RTW", "U",
        left=[("23", "VCCI", PW), ("21", "VCCP", PW), None, ("19", "SCL", I), ("20", "SDA", B),
              ("22", "~{INT}", "open_collector"), ("24", "~{RESET}", I), ("18", "ADDR", I), None,
              ("9", "GND", PW), ("25", "EP", P)],
        right=ports0 + [None] + ports1,
        footprint="Package_DFN_QFN:Texas_RTW_WQFN-24-1EP_4x4mm_P0.5mm_EP2.7x2.7mm",
        datasheet="https://www.ti.com/lit/ds/symlink/tca6416a.pdf",
        description="16-bit I2C GPIO expander, separate VCCI (I2C) and VCCP (ports) supplies, WQFN-24",
        keywords="I2C GPIO expander")


def ts3usb221a():
    return make_symbol(
        "TS3USB221A", "U",
        left=[("10", "VCC", PW), ("9", "S", I), ("6", "~{OE}", I), None, ("8", "D+", B), ("7", "D-", B), None,
              ("5", "GND", PW)],
        right=[("1", "1D+", B), ("2", "1D-", B), None, ("3", "2D+", B), ("4", "2D-", B)],
        footprint=f"{LIB}:TI_RSE_UQFN-10_1.5x2mm_P0.5mm",
        datasheet="https://www.ti.com/lit/ds/symlink/ts3usb221a.pdf",
        description="USB 2.0 high-speed 2:1 switch. S low: D=1D, S high: D=2D, ~OE high: all off",
        keywords="USB switch mux")


def tps22918():
    # QOD is typed passive: the datasheet allows tying it straight to VOUT (QOD section).
    return make_symbol(
        "TPS22918DBV", "U",
        left=[("1", "VIN", PW), ("3", "ON", I), ("4", "CT", P)],
        right=[("6", "VOUT", PO), ("5", "QOD", P), ("2", "GND", PW)],
        footprint="Package_TO_SOT_SMD:SOT-23-6",
        datasheet="https://www.ti.com/lit/ds/symlink/tps22918.pdf",
        description="5.5 V 2 A load switch with adjustable rise time (CT) and quick output discharge (QOD)",
        keywords="load switch")


def sn74lvc1g66():
    # KiCad's 74LVC1G66 puts power in a second unit; the generator places single-unit parts.
    return make_symbol(
        "SN74LVC1G66", "U",
        left=[("5", "VCC", PW), ("4", "C", I), None, ("1", "A", B)],
        right=[None, None, None, ("2", "B", B), None, ("3", "GND", PW)],
        footprint="Package_TO_SOT_SMD:SOT-23-5",
        datasheet="https://www.ti.com/lit/ds/symlink/sn74lvc1g66.pdf",
        description="Single bilateral analog switch, C high = A-B connected, 1.65-5.5 V",
        keywords="analog switch")


def rj45_5034():
    return make_symbol(
        "RJ45-5034-8P", "J",
        left=[(str(n), str(n), P) for n in range(1, 9)],
        right=[("9", "LEDL_A", P), ("10", "LEDL_K", P), ("11", "LEDR_A", P), ("12", "LEDR_K", P), None, None, None,
               ("SH", "SHIELD", P)],
        footprint=f"{LIB}:RJ45_JXTCONN_RJ45-5034-8P",
        datasheet="https://www.lcsc.com/datasheet/C51913060.pdf",
        description="Sunken RJ45 without magnetics, two LEDs: 1.1 mm into a board cutout, 8.8 mm above the board",
        keywords="RJ45 ethernet sunken")


def hx5008nl():
    left, right = [], []
    for ch in range(4):
        left += [(str(3 * ch + 1), f"TCT{ch + 1}", P), (str(3 * ch + 2), f"TD{ch + 1}+", P),
                 (str(3 * ch + 3), f"TD{ch + 1}-", P)]
        right += [(str(24 - 3 * ch), f"MCT{ch + 1}", P), (str(23 - 3 * ch), f"MX{ch + 1}+", P),
                  (str(22 - 3 * ch), f"MX{ch + 1}-", P)]
    return make_symbol(
        "HX5008NL", "T", left=left, right=right,
        footprint=f"{LIB}:Transformer_Pulse_HX5008NL",
        datasheet="https://www.lcsc.com/datasheet/C962544.pdf",
        description="Gigabit Ethernet transformer, 4 channels 1:1. TD/TCT = chip side, MX/MCT = cable side",
        keywords="ethernet magnetics transformer")


def emmc153():
    # The balls Samsung names; the rest are NC or RFU and stay unconnected.
    vss = ["A6", "C4", "E7", "G5", "H10", "J5", "K8", "N2", "N5", "P4", "P6"]
    return make_symbol(
        "eMMC_FBGA153", "U",
        left=[("M6", "CLK", I), ("M5", "CMD", B), None,
              *[(b, f"DAT{i}", B) for i, b in enumerate(("A3", "A4", "A5", "B2", "B3", "B4", "B5", "B6"))], None,
              ("K5", "~{RST}", I), ("H5", "DS", O)],
        right=[*[(b, "VCC", PW) for b in ("E6", "F5", "J10", "K9")], None,
               *[(b, "VCCQ", PW) for b in ("C6", "M4", "N4", "P3", "P5")], None, ("C2", "VDDI", P)],
        bottom=[(b, "VSS", PW) for b in vss],
        footprint="Package_BGA:LFBGA-153_11.5x13mm_Layout14x14_P0.5mm",
        datasheet="https://www.lcsc.com/datasheet/C499918.pdf",
        description="eMMC 5.1 flash, JEDEC 153-ball. VCC = 3.3 V flash supply, VCCQ = 1.8 V interface supply",
        keywords="eMMC flash")


def cm_connectors(csv_path: Path):
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    syms = []
    for conn, label in (("J1A", "A"), ("J1B", "B")):
        pins = [r for r in rows if r["connector"] == conn]
        left, right = [], []
        seen_out = set()
        for r in sorted(pins, key=lambda r: int(r["pin"])):
            n = int(r["pin"])
            name = r["cm4_name"]
            if r["cm5_name"] and r["cm5_name"] != name and not _same_power(name, r["cm5_name"]):
                name = f"{name}/{r['cm5_name']}"
            name = name.replace(" (Input)", "").replace(" (Output)", "")
            etype = _cm_type(name)
            if etype == PO:
                # One power-output pin per rail; the rest are passive, so ERC sees a single driver.
                etype = P if name in seen_out else PO
                seen_out.add(name)
            (left if n % 2 else right).append((str(n), name, etype))
        syms.append(make_symbol(
            f"CM4_CM5_{conn}", "J",
            left=left, right=right, min_width=40.64,
            footprint=f"{LIB}:Amphenol_10164227-1004A1RLF_2x50_P0.4mm",
            datasheet="https://datasheets.raspberrypi.com/cm4/cm4-datasheet.pdf",
            description=f"Raspberry Pi Compute Module 4/5 connector {label} (module pins "
                        f"{'1-100' if label == 'A' else '101-200'}). Pin names: CM4 name, then /CM5 name if different",
            keywords="Raspberry Pi CM4 CM5 compute module"))
    return syms


def _same_power(a: str, b: str) -> bool:
    strip = lambda s: s.replace("+", "").replace("CM4_", "").replace("CM5_", "").strip()
    return strip(a) == strip(b)


def _cm_type(name: str) -> str:
    if name == "GND":
        return PW
    if name.startswith("+5V") or name.startswith("5V"):
        return PW
    if name.startswith("CM4_3.3V") or name.startswith("CM4_1.8V"):
        return PO
    return P


def build(out_lib: Path, csv_path: Path):
    symbols = [txu0304(), txu0202(), tca6416a_rtw(), ts3usb221a(), tps22918(), sn74lvc1g66(), rj45_5034(),
               hx5008nl(), emmc153(),
               *cm_connectors(csv_path)]
    write_library(out_lib, symbols)
    return symbols
