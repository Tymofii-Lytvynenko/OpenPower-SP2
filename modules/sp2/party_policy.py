"""Political organization status inside an authorized domestic transaction."""

import polars as pl
from sp2.political_news import publish_party_status
from sp2.political_stability import PoliticalPolicyError, relative_stability
from sp2.systems.sp2_random_events import real32
from src.shared.state import GameState


def _active_roster(state: GameState, country: dict) -> pl.DataFrame:
    parties = state.tables.get("sp2_parties")
    fields = ("country_id", "party_id", "gvt_type", "status")
    if (
        parties is None or not {*fields, "in_power", "percentage"} <= set(parties.columns)
        or not all(parties.schema[key].is_integer() for key in fields)
        or parties.schema["in_power"] != pl.Boolean or not parties.schema["percentage"].is_float()
    ):
        raise PoliticalPolicyError("Party roster unavailable")
    regime = country.get("gvt_type")
    leader = country.get("leader_party_id")
    if (
        country.get("activated", True) is not True or type(regime) is not int
        or regime not in range(2, 10) or type(leader) is not int or leader <= 0
    ):
        raise PoliticalPolicyError("Party leadership unavailable")
    # Internal_Laws exposes only the incumbent in a single-party democracy.
    if regime == 8:
        raise PoliticalPolicyError("Government transition unavailable")
    local = parties.filter(pl.col("country_id") == country["id"])
    roster = local.filter(pl.col("gvt_type") == regime)
    if (
        local["party_id"].n_unique() != local.height or local["party_id"].null_count()
        or roster["in_power"].null_count()
        or not roster["status"].is_in([1, 2]).fill_null(False).all()
        or roster.filter("in_power").select("party_id", "status").rows() != [(leader, 1)]
    ):
        raise PoliticalPolicyError("Inconsistent party leadership")
    return roster


def change_party_status(state: GameState, country: dict, party_id: int, banned: bool) -> bool:
    """Stage country effects on the caller's row so other law edits compose in SDK order."""
    roster = _active_roster(state, country)
    selected = roster.filter(pl.col("party_id") == party_id)
    if selected.height != 1 or selected["in_power"].item():
        raise PoliticalPolicyError("Only a current opposition party can change status")
    status = 2 if banned else 1
    if selected["status"].item() == status:
        return False
    # SDK sp2_data_control_layer.cpp:1182–1204 would now switch to
    # single-party rule. That requires a separate atomic regime transition.
    if banned and country["gvt_type"] == 9 and (roster["status"] == 1).sum() <= 2:
        raise PoliticalPolicyError("At least two legal parties required")
    share = selected["percentage"].item()
    approval = country.get("gvt_approval")
    if share is None or not 0 <= share <= 1 or type(approval) is not float or not 0 <= approval <= 1:
        raise PoliticalPolicyError("Party support or approval unavailable")
    # SDK ChangePoliticalPartyStatus:1206–1224 applies half of current
    # popularity proportionally. Legalizing later is a new decision.
    shock = real32(real32(share) * (-0.5 if banned else 0.5))
    country["gvt_stability"] = relative_stability(country, shock)
    country["gvt_approval"] = min(1.0, real32(real32(approval) * real32(1.0 + shock)))
    actor = country["id"]
    parties = state.tables["sp2_parties"]
    match = (pl.col("country_id") == actor) & (pl.col("party_id") == party_id)
    state.update_table("sp2_parties", parties.with_columns(
        pl.when(match).then(status).otherwise(pl.col("status")).cast(parties.schema["status"]).alias("status")
    ))
    name = selected["name_id"].item() if "name_id" in selected else None
    publish_party_status(state, actor, party_id, name, banned, country.get("capital_id"))
    return True
