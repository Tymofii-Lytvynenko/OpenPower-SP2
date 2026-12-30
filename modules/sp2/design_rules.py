"""Player design requirements from SDK 1.5.7 sp2_create_design_window.cpp:240–563,842–909."""

from collections.abc import Mapping
from math import floor, isfinite

import polars as pl
from sp2.research_orders import BRANCHES, METRICS
from sp2.systems.sp2_research_and_design import DESIGN_CHARACTERISTICS, research_levels

_GUN = ("gun_range", "gun_precision", "gun_damage")
_MISSILE = ("missile_range", "missile_precision", "missile_damage")
_FULL_MISSILE = (*_MISSILE, "missile_payload")
_HULL = ("speed_and_maneuverability", "sensors", "armor")
_PROTECTED = (*_HULL, "countermeasures")
# Each option is a complete minimum. A dual-role unit may use both.
_OPTIONS = {
    **dict.fromkeys((2, 5, 6), ((*_HULL, *_GUN),)),
    3: ((*_HULL, *_GUN), (*_HULL, *_FULL_MISSILE)),
    4: ((*_HULL, *_FULL_MISSILE),),
    **dict.fromkeys((7, 10, 11), ((*_PROTECTED, *_GUN, *_FULL_MISSILE),)),
    8: ((*_PROTECTED, *_GUN),),
    **dict.fromkeys((9, 12, 17, 18), ((*_PROTECTED, *_FULL_MISSILE),)),
    **dict.fromkeys((13, 14, 15, 16), ((*_PROTECTED, *_GUN), (*_PROTECTED, *_FULL_MISSILE))),
    19: ((*_PROTECTED, "missile_payload", "missile_range"),),
    20: (_MISSILE,),
}


def design_types(tables: Mapping[str, pl.DataFrame], nuclear: bool) -> dict[int, int]:
    types = tables.get("sp2_unit_type_defs")
    if types is None or not {"id", "category"} <= set(types.columns) or types["id"].n_unique() != types.height:
        return {}
    return {
        kind: category for kind, category in types.select("id", "category").sort("id").iter_rows()
        if type(kind) is int and type(category) is int and kind in _OPTIONS
        and category in range(1, 5) and (kind != 20 or nuclear)
    }


def design_limits(
    tables: Mapping[str, pl.DataFrame], actor: int, kind: int, category: int,
) -> dict[str, int]:
    # A missing branch must not inherit simulator fixture technology.
    research = tables.get("sp2_country_research")
    fields = [f"max_{BRANCHES[category - 1]}_{name.lower()}" for name in METRICS]
    if research is None or not {"id", *fields} <= set(research.columns):
        return {}
    row = research.filter(pl.col("id") == actor).select(fields)
    if row.height != 1 or any(
        type(x) not in (int, float) or not isfinite(x) or not 0 <= x <= 10 for x in row.row(0)
    ):
        return {}
    unlocked = research_levels(research, actor, category)
    available = set().union(*_OPTIONS[kind])
    if kind in (7, 10, 11, 12, 17, 18):
        available.add("stealth")
    return {k: floor(unlocked[k]) if k in available else 0 for k in DESIGN_CHARACTERISTICS}


def design_blocker(kind: int, name: str, specs: Mapping[str, int], limits: Mapping[str, int]) -> str | None:
    if not limits or kind not in _OPTIONS:
        return "Research or unit type unavailable"
    options = _OPTIONS[kind]
    if not any(all(limits[key] for key in required) for required in options):
        return "Research required for this type"
    if not name.strip() or len(name) > 30 or not name.isprintable():
        return "Enter a name of up to 30 characters"
    if specs.keys() != limits.keys() or any(
        type(value) is not int or not 0 <= value <= limits[key] for key, value in specs.items()
    ):
        return "Check the available research levels"
    if not any(all(specs[key] for key in required) for required in options):
        if len(options) > 1 and all(specs[key] for key in set.intersection(*map(set, options))):
            return "Complete guns or missiles"
        missing = next(key for key in options[0] if not specs[key])
        title = "speed" if missing == "speed_and_maneuverability" else missing.replace("_", " ")
        return f"Requires {title} level 1"
    return None
