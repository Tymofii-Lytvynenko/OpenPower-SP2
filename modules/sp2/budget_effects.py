"""Immediate effects of funding decisions, separate from recurring settlement."""

import polars as pl
from sp2.systems.sp2_political_factors import calculate_probability_of_action

# SDK 1.5.7 sp2_economic_event_handler.cpp:148–157. Approval and relations
# saturate after each program, so client edit order cannot define the outcome.
PROGRAM_ORDER = tuple(
    "budget_expense_ratio_" + key
    for key in (
        "education",
        "environ",
        "government",
        "healthcare",
        "imf",
        "infra",
        "propaganda",
        "research",
        "telecom",
        "tourism",
    )
)

# SDK sp2_data_control_layer.cpp:1340–1474. A neutral dimension is ignored.
PREFERENCE_FIELDS = (
    "ai_individualism",
    "ai_hierarchical_distance",
    "ai_male_female",
    "gvt_stability",
)
_SOCIAL = (0.5, 0.25, 0.0, 0.5)
APPROVAL_PREFERENCES = {
    "education": _SOCIAL,
    "healthcare": _SOCIAL,
    "environ": (0.5, 0.25, 0.0, 0.0),
    "telecom": (1.0, 0.25, 0.5, 0.5),
}


class BudgetDataError(ValueError):
    """An existing country or relation cannot support the requested change."""


def relative_approval(selected: pl.DataFrame, shock: pl.Expr) -> pl.Expr:
    dtype = selected.schema["gvt_approval"]
    approval = selected["gvt_approval"][0]
    if not dtype.is_float() or approval is None or not 0.0 <= approval <= 1.0:
        raise BudgetDataError("Invalid current approval")
    # ChangeCountryApproval uses a relative REAL32 change at each transition.
    return (
        pl.when(pl.col("id") == selected["id"][0])
        .then(
            (
                pl.col("gvt_approval").cast(pl.Float32)
                * (pl.lit(1.0, dtype=pl.Float32) + shock)
            ).clip(0, 1)
        )
        .otherwise(pl.col("gvt_approval"))
        .cast(dtype)
        .alias("gvt_approval")
    )


def program_approval(
    selected: pl.DataFrame, field: str, delta: float
) -> pl.Expr | None:
    program = field.removeprefix("budget_expense_ratio_")
    if "gvt_approval" not in selected:
        return None
    if program in ("infra", "tourism"):
        weight = 1.0
    elif program in APPROVAL_PREFERENCES:
        targets = APPROVAL_PREFERENCES[program]
        ratings = []
        for key, target in zip(PREFERENCE_FIELDS, targets, strict=True):
            if target == 0.5:
                ratings.append(0.5)
                continue
            value = selected[key][0] if key in selected else None
            if type(value) not in (float, int) or not 0 <= value <= 1:
                raise BudgetDataError("Unavailable budget preference")
            ratings.append(value)
        weight = 0.5 + calculate_probability_of_action(*ratings, *targets)
    else:
        return None
    change = pl.lit(delta, dtype=pl.Float32) * pl.lit(0.25, dtype=pl.Float32)
    return relative_approval(selected, change * pl.lit(weight, dtype=pl.Float32))


def program_relations(
    countries: pl.DataFrame,
    pairs: pl.DataFrame | None,
    actor: int,
    field: str,
    delta: float,
) -> pl.DataFrame | None:
    if field not in ("budget_expense_ratio_imf", "budget_expense_ratio_propaganda"):
        return None
    if pairs is None and "activated" not in countries:
        # Standalone economic scenarios have no diplomatic roster or pairs.
        return None
    peers = countries.filter(pl.col("id") != actor)
    if "activated" in peers:
        peers = peers.filter(pl.col("activated"))
    if peers.is_empty():
        return None
    if (
        pairs is None
        or not {"country_a", "country_b", "relation"} <= set(pairs.columns)
        or not pairs.schema["relation"].is_float()
    ):
        raise BudgetDataError("Budget relations unavailable")

    # The server stores one symmetric value per pair and skips inactive peers.
    # Validate the actor's observations before changing either table.
    a, b = pl.col("country_a"), pl.col("country_b")
    peer = pl.when(a == actor).then(b).when(b == actor).then(a)
    affected = peer.is_in(peers["id"].implode())
    observed = pairs.filter(affected)
    if (
        observed.height != peers.height
        or observed.select(peer.n_unique()).item() != peers.height
        or observed["relation"].null_count()
        or not observed["relation"].is_between(-100.0, 100.0).all()
    ):
        raise BudgetDataError("Incomplete budget relations")
    # SDK sp2_ehe_constants.h:25 and sp2_data_access_layer.cpp:813–838.
    direction = 15.0 if field == "budget_expense_ratio_imf" else -15.0
    shift = pl.lit(delta, dtype=pl.Float32) * pl.lit(direction, dtype=pl.Float32)
    relation = pl.col("relation")
    return pairs.with_columns(
        pl.when(affected)
        .then((relation.cast(pl.Float32) + shift).clip(-100, 100))
        .otherwise(relation)
        .cast(pairs.schema["relation"])
        .alias("relation")
    )
