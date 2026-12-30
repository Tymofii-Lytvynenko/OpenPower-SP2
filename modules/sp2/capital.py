"""Capital selection shared by the constitutional form and its server handler."""

from collections.abc import Mapping
from dataclasses import dataclass

import polars as pl
from sp2.authority import authorized
from sp2.capital_location import REGION_CAPITAL
from sp2.domestic import DomesticAction, DomesticResult, execute_domestic
from sp2.political_news import publish_capital_change
from sp2.transactions import atomic
from src.shared.actions import GameAction
from src.shared.state import GameState


@dataclass
class CapitalAction(GameAction):
    actor_country_id: int
    capital_id: int
    martial_law: bool | None = None


def capital_choices(tables: Mapping[str, pl.DataFrame], actor: int) -> dict[int, str]:
    """SDK ChangeCapitalID requires political and military control."""
    regions = tables.get("sp2_territories")
    cities = tables.get("sp2_cities")
    if (
        regions is None
        or cities is None
        or not {"id", "region_id"} <= set(cities.columns)
        or not {"id", "country_id", "military_owner_id"} <= set(regions.columns)
    ):
        return {}
    owned = regions.filter(
        (pl.col("country_id") == actor) & (pl.col("military_owner_id") == actor)
    )["id"]
    local = cities.filter(pl.col("region_id").is_in(owned.implode()))
    choices = {
        r["id"]: r.get("name") or f"City #{r['id']}"
        for r in local.iter_rows(named=True)
    }
    if choices:
        return dict(sorted(choices.items(), key=lambda item: (item[1], item[0])))
    # GSS uses a high bit to distinguish a cityless country's region capital.
    return {REGION_CAPITAL | rid: f"Region #{rid}" for rid in sorted(owned)}


@atomic
def execute_capital(state: GameState, action: CapitalAction) -> DomesticResult:
    actor = action.actor_country_id
    if (
        not authorized(state, action.player_id, actor)
        or type(action.capital_id) is not int
    ):
        return DomesticResult(False, "Invalid capital request")
    countries = state.tables["sp2_countries"]
    row = countries.filter(pl.col("id") == actor).row(0, named=True)
    if (
        row.get("capital_id") is None
        or not isinstance(row.get("gvt_stability"), float)
        or not 0 <= row["gvt_stability"] <= 1
        or row.get("gvt_type") not in range(2, 10)
        or not row.get("activated", True)
        or row["capital_id"] == action.capital_id
        or action.capital_id not in capital_choices(state.tables, actor)
    ):
        return DomesticResult(False, "Unavailable capital")
    if action.martial_law is not None:
        result = execute_domestic(
            state,
            DomesticAction(action.player_id, actor, "martial_law", action.martial_law),
        )
        if not result.accepted:
            return result
    # ConfirmChangeCapitalID applies a proportional five percent loss.
    match = pl.col("id") == actor
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.when(match)
            .then(action.capital_id)
            .otherwise(pl.col("capital_id"))
            .cast(countries.schema["capital_id"])
            .alias("capital_id"),
            pl.when(match)
            .then(pl.col("gvt_stability") * 0.95)
            .otherwise(pl.col("gvt_stability"))
            .cast(countries.schema["gvt_stability"])
            .alias("gvt_stability"),
        ),
    )
    publish_capital_change(state, actor, row["capital_id"], action.capital_id)
    return DomesticResult(True, "Capital moved")
