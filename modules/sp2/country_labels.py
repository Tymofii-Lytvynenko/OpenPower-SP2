"""Country identity formatting shared by setup and in-game presentations."""

from collections.abc import Mapping

import polars as pl
from sp2.capital import REGION_CAPITAL
from src.shared.ui_sdk import Snapshot

# Keep Internal_Laws and Event_Log in the serialized EInternalLaws order.
LAW_LABELS = {
    "freedom_of_speech": "Free speech",
    "freedom_of_demonstration": "Demonstrations",
    "women_suffrage": "Women's suffrage",
    "number_of_children": "Number of children",
    "contraception": "Contraception",
    "abortion": "Abortion",
    "child_labor": "Child labor",
    "polygamy": "Polygamy",
    "same_sex_marriage": "Same-sex marriage",
}


def country_label(state: Snapshot, country_id: int | str | None) -> str:
    """Keep old checkpoints and synthetic worlds usable without localized data."""
    key = str(country_id or "").strip()
    labels = state.globals.get("sp2_country_labels")
    if isinstance(labels, Mapping):
        label = labels.get(key)
        if isinstance(label, str) and label:
            return label
    return f"Country {key or 'N/A'}"


def capital_label(state: Snapshot, row: dict) -> str:
    # A saved capital can be outside the list of currently legal relocation targets.
    key = row.get("capital_id")
    fallback = row.get("capital") or "Unavailable"
    if type(key) is not int or key <= 0:
        return fallback
    if key & REGION_CAPITAL:
        region = key ^ REGION_CAPITAL
        return state.globals.get("sp2_region_labels", {}).get(str(region)) or fallback
    cities = state.tables.get("sp2_cities")
    if cities is None or not {"id", "name"} <= set(cities.columns):
        return fallback
    matches = cities.filter(pl.col("id") == key)
    return (matches["name"].item() or fallback) if matches.height == 1 else fallback


def active_parties(state: Snapshot, row: dict, *, internal_laws: bool = False) -> list[dict]:
    parties = state.tables.get("sp2_parties")
    if not row or parties is None or not {"country_id", "party_id"} <= set(parties.columns):
        return []
    selected = parties.filter(pl.col("country_id") == row["id"])
    # The save includes separate ruling parties for hypothetical regimes.
    # Combining them yields several ruling parties and shares above 100%.
    if "gvt_type" in selected.columns:
        if row.get("gvt_type") is None:
            return []
        # SDK GInternalLawsWindow shows only the incumbent from the
        # multiparty roster under single-party democracy.
        if internal_laws and row["gvt_type"] == 8:
            if "in_power" not in selected.columns:
                return []
            selected = selected.filter((pl.col("gvt_type") == 9) & pl.col("in_power"))
        else:
            selected = selected.filter(pl.col("gvt_type") == row["gvt_type"])
    elif internal_laws and row.get("gvt_type") == 8:
        return []
    labels = state.globals.get("sp2_party_labels", {})
    return [
        dict(p, label=labels.get(str(p.get("name_id")), str(p["party_id"])))
        for p in selected.iter_rows(named=True)
    ]
