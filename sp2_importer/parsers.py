"""Modular parsers for supported SuperPower 2 XML configuration and data files."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def ai_aggressiveness(path: Path) -> float:
    """Read the single-player setting with the SDK server default for absent options."""
    if not path.is_file():
        return 0.5
    raw = ET.parse(path).getroot().findtext("GameOptions/AI_AGGRESSIVENESS")
    if raw is None:
        return 0.5
    value = float(raw)
    if not 0 <= value <= 1:
        raise ValueError("AI_AGGRESSIVENESS must be between zero and one")
    return value


def parse_server_config(path: Path) -> dict[str, Any]:
    """Extract documented simulation parameters from sp2_cfg_server.xml."""
    if not path.is_file():
        return {}
    root = ET.parse(path).getroot()
    gameplay = root.find("Gameplay")
    ai = root.find("AI")
    map_cfg = root.find("MAP")

    def _int(parent: ET.Element | None, tag: str, default: int) -> int:
        if parent is None:
            return default
        raw = (parent.findtext(tag) or "").strip()
        try:
            return int(raw)
        except ValueError:
            return default

    def _float(parent: ET.Element | None, tag: str, default: float) -> float:
        if parent is None:
            return default
        raw = (parent.findtext(tag) or "").strip()
        try:
            return float(raw)
        except ValueError:
            return default

    return {
        "starting_year": _int(gameplay, "Starting_Year", 2001),
        "nuke_speed_days": _float(gameplay, "NukeSpeed", 3.0),
        "amds_long_range_success": _float(gameplay, "AMDSLongRangeSuccessChances", 60.0) / 100.0,
        "amds_short_range_success": _float(gameplay, "AMDSShortRangeSuccessChances", 50.0) / 100.0,
        "max_production_money_per_day": _float(
            gameplay, "MaxProductionMoneyPerDay", 2_000_000.0
        ),
        "ai_iteration_period": _float(ai, "ITERATION_PERIOD", 2.0),
        "combat_iteration_period": _float(ai, "COMBAT_ITERATION_PERIOD", 0.1),
        "region_graph_relpath": (
            (map_cfg.findtext("Region_Graph") or "").strip() if map_cfg is not None else ""
        ),
    }


def parse_unit_types(path: Path) -> list[dict[str, Any]]:
    """Parse military unit type definitions from data/military/unit_types.xml if present."""
    if not path.is_file():
        return []
    root = ET.parse(path).getroot()
    rows: list[dict[str, Any]] = []
    for index, elem in enumerate(root):
        unit_id = elem.attrib.get("id") or elem.attrib.get("ID") or elem.findtext("ID") or str(index + 1)
        name = elem.attrib.get("name") or elem.findtext("Name") or elem.tag
        rows.append(
            {
                "id": str(unit_id).strip(),
                "name": str(name).strip(),
                "category": elem.tag,
            }
        )
    return rows


# Ordered mapping from common.xml <ProductionTable> XML tags to SP2 EUnitType IDs (1..20).
_PRODUCTION_TAG_TO_TYPE_ID: tuple[tuple[str, int], ...] = (
    ("Infantry", 1),
    ("InfantryVehicle", 2),
    ("AirDefense", 3),
    ("MobileLauncher", 4),
    ("Tank", 5),
    ("ArtilleryGun", 6),
    ("AttackHelicopter", 7),
    ("TransportHelicopter", 8),
    ("ASWHelicopter", 9),
    ("FighterAircraft", 10),
    ("AttackAircraft", 11),
    ("Bomber", 12),
    ("PatrolCraft", 13),
    ("Corvette", 14),
    ("Frigate", 15),
    ("Destroyer", 16),
    ("AttackSubmarine", 17),
    ("BallisticMissileSubmarine", 18),
    ("AircraftCarrier", 19),
    ("BallisticMissile", 20),
)


def parse_common_config(path: Path, *, strict_production: bool = False) -> dict[str, Any]:
    """Parse `data/config/common.xml` (ProductionTable, Research NbDays, AMDS, and economy constants)."""
    if not path.is_file():
        return {
            "scalars": {},
            "research_days": [],
            "production_table": [],
        }
    root = ET.parse(path).getroot()

    def _f(elem: ET.Element | None, tag: str, default: float) -> float:
        if strict_production and tag in {
            "InfantryValue", "SellingUnitCostRatio", "TimeBeforeProduction", "UnitsPerDay"
        }:
            value = float((elem.findtext(tag) if elem is not None else None) or "nan")
            if not 0 < value < float("inf"):
                raise ValueError(f"Invalid or missing production value: {tag}")
            return value
        if elem is None:
            return default
        raw = (elem.findtext(tag) or "").strip()
        try:
            return float(raw)
        except ValueError:
            return default

    research_elem = root.find("Research")
    scalars = {
        "infantry_value": _f(root, "InfantryValue", 5000.0),
        "selling_unit_cost_ratio": _f(root, "SellingUnitCostRatio", 1.25),
        "amds_research_cost": _f(root, "AMDS_RESEARCH_COST", 30_000_000_000.0),
        "amds_research_time_days": _f(root, "AMDS_RESEARCH_TIME", 730.0),
        "normal_research_budget": _f(research_elem, "NormalResearchBudget", 600_000_000.0),
    }

    nb_days_elem = research_elem.find("NbDays") if research_elem is not None else None
    research_days: list[dict[str, Any]] = []
    for lvl in range(10):
        research_days.append(
            {
                "level": lvl,
                "days_to_complete": _f(nb_days_elem, f"Lvl{lvl}", float(100 * (2**lvl))),
            }
        )

    prod_elem = root.find("ProductionTable")
    production_table: list[dict[str, Any]] = []
    if prod_elem is not None:
        for xml_tag, type_id in _PRODUCTION_TAG_TO_TYPE_ID:
            node = prod_elem.find(xml_tag)
            if node is None:
                continue
            production_table.append(
                {
                    "unit_type_id": type_id,
                    "unit_type_name": xml_tag,
                    "time_before_production_days": _f(node, "TimeBeforeProduction", 15.0),
                    "units_per_day": _f(node, "UnitsPerDay", 1.0),
                }
            )

    return {
        "scalars": scalars,
        "research_days": research_days,
        "production_table": production_table,
    }


def parse_ehe_defaults(path: Path) -> dict[str, int | float]:
    """Only scalar metadata is supported. Original weights never enter the policy registry."""
    from math import isfinite

    root = ET.parse(path).getroot()
    if root.tag == "ENTITY_LIST":
        # Expanded installations lack DEFAULT_SETTINGS. Only a unanimous
        # inertia is safe to expose as shared pilot metadata.
        values = {float(e.findtext("INERTIA", "nan")) for e in root.findall("ENTITY")}
        if len(values) != 1:
            raise ValueError("No shared EHE inertia")
        inertia = values.pop()
        if not isfinite(inertia) or inertia < 0:
            raise ValueError("Invalid EHE inertia")
        return {"inertia": inertia}
    if root.tag != "EHE_ENTITIES":
        raise ValueError("Unexpected EHE root")
    result: dict[str,int|float]={}
    for key,kind in (("INERTIA",float),("OBJECTIVE_REVIEW_PERIOD",float),("MAX_PLAN_DEPTH",int)):
        raw=root.findtext("DEFAULT_SETTINGS/"+key)
        if raw is not None:
            number=kind(raw)
            if not isfinite(number) or number<0:
                raise ValueError("Invalid EHE default")
            result[key.lower()]=number
    return result

