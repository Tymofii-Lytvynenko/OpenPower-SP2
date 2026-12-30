"""BYOD parsers for SuperPower 2 combat data: efficiency matrices, unit types, and characteristics.

Sources in a local SP2 installation (never committed to Git):
- data/military/unit_types.xml
- data/military/types_characteristics.xml
- data/military/efficiency.dat (loose file or inside sp2.glm archive)
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from math import isfinite
from pathlib import Path
from typing import Any

# SDK c_UnitTypeXMLName is zero-based. Imported design type IDs start at one.
_TYPE_NAMES = (
    "Infantry", "InfantryVehicle", "AirDefense", "MobileLauncher", "Tank",
    "ArtilleryGun", "AttackHelicopter", "TransportHelicopter", "ASWHelicopter",
    "FighterAircraft", "AttackAircraft", "Bomber", "PatrolCraft", "Corvette",
    "Frigate", "Destroyer", "AttackSubmarine", "BallisticMissileSubmarine",
    "AircraftCarrier", "BallisticMissile",
)


def battle_layout(path: Path) -> list[dict[str, Any]]:
    """Read only placement metadata for the scene and its mirrored formations."""
    if not path.is_file():
        return []
    rows = []
    for scene in ET.parse(path).getroot().findall("Scenes/*"):
        for side in ("Ally", "Enemy"):
            for unit in scene.findall(f"UnitsPosition/{side}/*"):
                rows.append({
                    "theme": scene.tag, "ally": side == "Ally",
                    "unit_type_id": _TYPE_NAMES.index(unit.tag) + 1,
                    "x": float(unit.findtext("X", "nan")), "y": float(unit.findtext("Y", "nan")),
                })
                if not all(isfinite(rows[-1][axis]) for axis in ("x", "y")):
                    raise ValueError(f"Invalid battle position for {unit.tag}")
    return rows


def battle_strategies(path: Path, strings: Mapping[int, str]) -> list[dict[str, Any]]:
    """Import the installed theme's orders in combo order (SDK battle overview, 967–1052)."""
    if not path.is_file():
        return []
    rows = []
    seen: set[int] = set()
    for item in ET.parse(path).getroot().findall("Strategies/*"):
        key = int(item.findtext("StringID") or 0)
        domain = item.findtext("BattleType", "Any")
        if key <= 0 or key in seen or domain not in ("Any", "Ground", "Naval"):
            raise ValueError("Invalid battle strategy ID or domain")
        seen.add(key)
        actions: dict[int, str] = {}
        for order in item.findall("Actions/*"):
            kind = _TYPE_NAMES.index(order.tag) + 1
            if kind in actions or order.text not in ("Attack", "Defend"):
                raise ValueError(f"Invalid battle order for {order.tag}")
            actions[kind] = order.text
        retreat = item.tag == "Retreat"
        if (not actions and item.tag != "Manual") or (retreat and "Attack" in actions.values()):
            raise ValueError("Inconsistent battle strategy")
        rows.append({
            "strategy_id": key, "name": strings.get(key) or item.tag,
            "domain": domain, "retreat": retreat,
            "attack": sorted(t for t, action in actions.items() if action == "Attack"),
            "defend": sorted(t for t, action in actions.items() if action == "Defend"),
        })
    return rows

# XML tag -> normalized column name in sp2_unit_type_characteristics
_CHARACTERISTIC_TAGS: tuple[tuple[str, str], ...] = (
    ("Speed", "speed"),
    ("Sensors", "sensors"),
    ("GunRange", "gun_range"),
    ("GunPrecision", "gun_precision"),
    ("GunDamage", "gun_damage"),
    ("MissilePayload", "missile_payload"),
    ("MissileRange", "missile_range"),
    ("MissilePrecision", "missile_precision"),
    ("MissileDamage", "missile_damage"),
    ("Stealth", "stealth"),
    ("CounterMesures", "countermeasures"),  # Original SP2 XML spelling
    ("Armor", "armor"),
)


def extract_file_from_glm(
    glm_path: Path,
    target_dir: str,
    target_filename: str,
) -> bytes | None:
    """Read a single uncompressed file entry from a Golem `.glm` archive (read-only)."""
    if not glm_path.is_file():
        return None
    norm_dir = target_dir.strip().lower().replace("\\", "/")
    norm_file = target_filename.strip().lower()

    with glm_path.open("rb") as fh:
        raw_count = fh.read(4)
        if len(raw_count) < 4:
            return None
        num_dirs = struct.unpack("<I", raw_count)[0]
        for _ in range(num_dirs):
            raw_dlen = fh.read(4)
            if len(raw_dlen) < 4:
                return None
            dlen = struct.unpack("<I", raw_dlen)[0]
            dname = fh.read(dlen).rstrip(b"\x00").decode("latin1", errors="replace").lower()
            raw_nfiles = fh.read(4)
            if len(raw_nfiles) < 4:
                return None
            nfiles = struct.unpack("<I", raw_nfiles)[0]
            for _ in range(nfiles):
                flen = struct.unpack("<I", fh.read(4))[0]
                fname = fh.read(flen).rstrip(b"\x00").decode("latin1", errors="replace").lower()
                foff, fsize = struct.unpack("<QQ", fh.read(16))
                flag = fh.read(1)[0]
                if dname == norm_dir and fname == norm_file:
                    if flag != 0:
                        return None
                    fh.seek(foff)
                    return fh.read(fsize)
    return None


def parse_combat_efficiency_text(raw_text: str, *, strict: bool = False) -> list[dict[str, Any]]:
    """Parse `efficiency.dat` (Gun Efficiency + Missile Efficiency N x N matrices)."""
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    gun_rows: list[list[float]] = []
    missile_rows: list[list[float]] = []
    section: str | None = None

    for line in lines:
        low = line.lower()
        if "gun" in low and "efficiency" in low:
            section = "gun"
            continue
        if "missile" in low and "efficiency" in low:
            section = "missile"
            continue
        if section is None:
            continue
        vals = [float(tok) for tok in line.split()]
        if section == "gun":
            gun_rows.append(vals)
        else:
            missile_rows.append(vals)

    if strict and any(
        len(matrix) != 20 or any(len(row) != 20 or not all(map(isfinite, row)) for row in matrix)
        for matrix in (gun_rows, missile_rows)
    ):
        raise ValueError("Incomplete SP2 combat efficiency matrix")
    n_types = max(len(gun_rows), len(missile_rows))
    records: list[dict[str, Any]] = []
    for atk_idx in range(n_types):
        g_row = gun_rows[atk_idx] if atk_idx < len(gun_rows) else []
        m_row = missile_rows[atk_idx] if atk_idx < len(missile_rows) else []
        n_cols = max(len(g_row), len(m_row), n_types)
        for tgt_idx in range(n_cols):
            records.append(
                {
                    "attacker_type_id": atk_idx + 1,
                    "target_type_id": tgt_idx + 1,
                    "gun_efficiency": float(g_row[tgt_idx]) if tgt_idx < len(g_row) else 0.0,
                    "missile_efficiency": float(m_row[tgt_idx]) if tgt_idx < len(m_row) else 0.0,
                }
            )
    return records


def load_combat_efficiency_table(mod_dir: Path, *, strict: bool = False) -> list[dict[str, Any]]:
    """Load `efficiency.dat` from loose `data/military/efficiency.dat` or `sp2.glm`."""
    loose = mod_dir / "data" / "military" / "efficiency.dat"
    if loose.is_file():
        return parse_combat_efficiency_text(loose.read_text(encoding="latin1"), strict=strict)
    raw = extract_file_from_glm(mod_dir / "sp2.glm", "./data/military/", "efficiency.dat")
    if raw is None:
        if strict:
            raise ValueError("Missing SP2 combat efficiency matrix")
        return []
    return parse_combat_efficiency_text(raw.decode("latin1"), strict=strict)


def parse_unit_type_definitions(xml_path: Path, *, strict: bool = False) -> list[dict[str, Any]]:
    """Parse `data/military/unit_types.xml` with full SDK combat timing and HP fields."""
    if not xml_path.is_file():
        return []
    root = ET.parse(xml_path).getroot()
    rows: list[dict[str, Any]] = []
    for index, elem in enumerate(root):
        if strict and any(not (elem.findtext(tag) or "").strip() for tag in (
            "ID", "HP", "Category", "GunFireRate", "MissileFireRate", "MissileRearmingDelay"
        )):
            raise ValueError(f"Incomplete unit type at index {index}")
        raw_id = elem.findtext("ID") or elem.attrib.get("id") or elem.attrib.get("ID") or str(index + 1)
        raw_name = elem.findtext("NAME") or elem.findtext("Name") or elem.attrib.get("name") or "0"
        rows.append(
            {
                "id": int(str(raw_id).strip()),
                "name_stid": int(str(raw_name).strip()) if str(raw_name).strip().isdigit() else 0,
                "hp": int(float((elem.findtext("HP") or "100").strip())),
                "category": int(float((elem.findtext("Category") or "0").strip())),
                "gun_fire_rate": float((elem.findtext("GunFireRate") or "-1").strip()),
                "missile_fire_rate": float((elem.findtext("MissileFireRate") or "-1").strip()),
                "missile_rearming_delay": float((elem.findtext("MissileRearmingDelay") or "-1").strip()),
            }
        )
    return rows


def parse_unit_type_characteristics(xml_path: Path, *, strict: bool = False) -> list[dict[str, Any]]:
    """Parse `data/military/types_characteristics.xml` (20 unit types x 10 tech levels)."""
    if not xml_path.is_file():
        if strict:
            raise ValueError("Missing SP2 unit characteristics")
        return []
    root = ET.parse(xml_path).getroot()
    rows: list[dict[str, Any]] = []
    for unit_elem in root.findall("UnitType"):
        raw_type = (unit_elem.findtext("Type") or "").strip()
        if not raw_type:
            continue
        type_id = int(raw_type)
        density = float((unit_elem.findtext("Density") or "0.0").strip())

        levels_by_col: dict[str, list[float]] = {}
        for xml_tag, col_name in _CHARACTERISTIC_TAGS:
            node = unit_elem.find(xml_tag)
            vals: list[float] = []
            for lvl in range(1, 11):
                txt = node.findtext(f"Lvl{lvl}") if node is not None else None
                if strict and (not txt or not txt.strip() or not isfinite(float(txt))):
                    raise ValueError(f"Invalid unit characteristic {type_id}/{col_name}/{lvl}")
                vals.append(float(txt.strip()) if txt and txt.strip() else 0.0)
            levels_by_col[col_name] = vals

        for lvl_idx in range(10):
            rec: dict[str, Any] = {
                "unit_type_id": type_id,
                "level": lvl_idx + 1,
                "density": density,
            }
            for _, col_name in _CHARACTERISTIC_TAGS:
                rec[col_name] = levels_by_col[col_name][lvl_idx]
            rows.append(rec)
    if strict and sorted(row["unit_type_id"] for row in rows) != [
        tid for tid in range(1, 21) for _ in range(10)
    ]:
        raise ValueError("Incomplete SP2 unit characteristics")
    return rows
