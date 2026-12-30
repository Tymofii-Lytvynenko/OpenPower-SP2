"""Foreign ground and air acquisition during scheduled war reviews."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from math import floor, isfinite
from typing import cast

import polars as pl
from sp2.authority import foreign_principal
from sp2.design_pricing import DESIGN_FIELDS, design_price
from sp2.field_defense import scheduled_defenders
from sp2.field_values import valued_units
from sp2.research_orders import BRANCHES, METRICS
from sp2.reserve_planner import managed_equipment
from sp2.systems.naval_routes import coastal_sites
from sp2.systems.sp2_combat_tables import (
    UNIT_CATEGORY_AIR,
    UNIT_CATEGORY_GROUND,
    UNIT_CATEGORY_NAVAL,
)
from sp2.systems.sp2_deployment import RESERVE
from sp2.systems.sp2_production_and_market import (
    blocked_weapon_sellers,
    builder_capacity,
    country_military_production_value,
    foreign_builders,
    queue_full,
    reserve_group_id,
)
from sp2.systems.sp2_random_events import real32
from sp2.systems.sp2_research_and_design import research_levels
from sp2.systems.treaty_access import active_allies
from sp2.treasury import balance_field
from sp2.treaty_finance import current_budgets
from sp2.war_positions import (
    Position,
    confirmed_entries,
    force_totals,
    review_positions,
)
from src.shared.state import GameState

Tables = Mapping[str, pl.DataFrame]
# SDK 1.5.7 sp2_ai.h:32–51 and sp2_ai.cpp:1799–1980. The final
# type is the fallback when no earlier share is below its threshold.
_TARGETS = {
    UNIT_CATEGORY_GROUND: ((2, 0.30), (6, 0.30), (5, 0.20), (3, 0.15), (4, 0.05)),
    UNIT_CATEGORY_AIR: ((8, 0.38), (10, 0.22), (7, 0.20), (11, 0.10), (12, 0.05)),
    # BuildNavalUnits includes ASW helicopters in the denominator and
    # excludes corvettes. The final submarine type is the source fallback.
    UNIT_CATEGORY_NAVAL: (
        (13, 0.40),
        (15, 0.25),
        (16, 0.15),
        (17, 0.10),
        (19, 0.05),
        (9, 0.05),
        (18, 0.05),
    ),
}


@dataclass(frozen=True, slots=True)
class Prototype:
    category: int
    kind: int
    levels: tuple[int, ...]

    def specs(self) -> dict[str, int]:
        return dict(zip(DESIGN_FIELDS, self.levels, strict=True))


@dataclass(frozen=True, slots=True)
class Acquisition:
    principal: str
    actor: int
    qty: int
    lot: int = 0
    design: int = 0
    builder: int = 0
    prototype: Prototype | None = None


def needed_type(category: int, counts: Mapping[int, int]) -> int:
    targets = _TARGETS[category]
    total = sum(counts.get(kind, 0) for kind, _ in targets)
    for kind, threshold in targets[:-1]:
        if not total or real32(counts.get(kind, 0) / total) < real32(threshold):
            return kind
    return targets[-1][0]


def weakest_branch(
    values: pl.DataFrame, actor: int, active: pl.DataFrame, *, coastal: bool
) -> int:
    # FindUnitTypeRanks is absent from the SDK. Rank current roster value
    # by branch, including nations with no equipment, as in the rankings system.
    scores = values.group_by("owner_id").agg(
        *(
            pl.col("value").filter(pl.col("category") == cat).sum().alias(str(cat))
            for cat in _TARGETS
        )
    )
    ranks = (
        active.join(scores, left_on="id", right_on="owner_id", how="left")
        .fill_null(0)
        .sort("id")
    )
    ranks = ranks.with_columns(
        *(pl.col(str(cat)).rank("ordinal", descending=True) for cat in _TARGETS)
    ).filter(pl.col("id") == actor)
    # SDK sp2_ai.cpp:1641–1670 gives ground, then air precedence on ties.
    branches = [cat for cat in _TARGETS if coastal or cat != UNIT_CATEGORY_NAVAL]
    return max(branches, key=lambda cat: ranks[str(cat)].item())


_branch = weakest_branch


def _research_quote(
    tables: Tables,
    actor: int,
    category: int,
    kind: int,
) -> tuple[float, Prototype | None] | None:
    research = tables.get("sp2_country_research")
    if category not in _TARGETS:
        return None
    branch = BRANCHES[category - 1]
    fields = [f"max_{branch}_{metric.lower()}" for metric in METRICS]
    if research is None or not {"id", *fields} <= set(research.columns):
        return None
    observed = research.filter(pl.col("id") == actor)
    if observed.height != 1 or any(observed[col].null_count() > 0 for col in fields):
        return None
    levels = research_levels(research, actor, category)
    if not all(isfinite(x) and 0 <= x <= 10 for x in levels.values()):
        return None
    # SDK CreateNewOptimalDesign checks the entire branch before masking.
    # A market reference quote alone is insufficient authority to design.
    unlocked = all(x >= 1 for x in levels.values())
    if category == UNIT_CATEGORY_GROUND:
        levels["stealth"] = levels["countermeasures"] = 0
    specs = tuple(floor(levels[name]) for name in DESIGN_FIELDS)
    return design_price(kind, specs, 0.0), Prototype(
        category, kind, specs
    ) if unlocked else None


def _domestic_order(
    tables: Tables,
    principal: str,
    actor: int,
    qty: int,
    own: pl.DataFrame,
    ceiling: float,
    quote: tuple[float, Prototype | None] | None,
) -> Acquisition | None:
    # ExecuteBuildUnits only considers improvements to an affordable top design.
    affordable = own.filter(pl.col("cost") <= ceiling)
    fallback = (
        Acquisition(
            principal,
            actor,
            qty,
            design=cast(list[int], affordable["design_id"].to_list())[0],
        )
        if affordable.height
        else None
    )
    if (
        not quote
        or quote[0] > ceiling
        or not quote[1]
        or (own.height and own["cost"][0] > ceiling)
    ):
        return fallback
    draft = quote[1]
    types = tables.get("sp2_unit_type_defs")
    if types is None or types.filter(pl.col("id") == draft.kind)[
        "category"
    ].to_list() != [draft.category]:
        return fallback
    if own.height:
        if not DESIGN_FIELDS.keys() <= set(own.columns):
            return fallback
        current = own.select(*DESIGN_FIELDS).row(0)
        if any(x is None or not 0 <= x <= 10 for x in current):
            return fallback
        if not any(new > old for new, old in zip(draft.levels, current, strict=True)):
            return fallback
        # Different characteristics may have the same price. Reuse a prior
        # upgrade even when the older design still sorts first.
        matching = affordable.filter(**draft.specs())
        if matching.height:
            design_id = cast(list[int], matching["design_id"].to_list())[0]
            return Acquisition(principal, actor, qty, design=design_id)
    return Acquisition(principal, actor, qty, prototype=draft)


def _productive(country: Mapping) -> bool:
    capacity = builder_capacity(country.get("gdp_value"), country.get("infrastructure"))
    return capacity is not None and capacity > 0


def _used_market_offer(
    tables: Tables,
    countries: pl.DataFrame,
    designs: pl.DataFrame,
    principal: str,
    actor: int,
    qty: int,
    threshold: float,
    limit: float,
) -> Acquisition | None:
    blocked = blocked_weapon_sellers(tables, actor)
    listings = tables["sp2_selling_units"]
    training = tables.get("sp2_training_queue")
    if training is not None and training.height:
        listings = listings.join(training, on="unit_id", how="anti")
    reserves = tables["sp2_unit_groups"].filter(
        pl.col("status") == RESERVE, pl.col("region_id") == 0
    )
    offers = (
        tables["sp2_units"]
        .join(listings, on="unit_id", how="semi")
        .join(reserves, on=["owner_id", "group_id"], how="semi")
        .filter(pl.col("owner_id").is_in(countries.filter("activated")["id"].implode()))
        .filter(pl.col("qty") > 0, ~pl.col("owner_id").is_in([actor, *blocked]))
        .join(designs.select("design_id", "cost"), on="design_id", how="inner")
        .with_columns(pl.col("qty").clip(upper_bound=qty))
        .filter(pl.col("cost") > threshold, pl.col("cost") * pl.col("qty") <= limit)
        .sort("cost", "unit_id", descending=[True, False])
    )
    if offers.height:
        offer_qty = cast(list[int], offers["qty"].to_list())[0]
        offer_lot = cast(list[int], offers["unit_id"].to_list())[0]
        return Acquisition(principal, actor, offer_qty, lot=offer_lot)
    return None


def _foreign_build_order(
    tables: Tables,
    countries: pl.DataFrame,
    designs: pl.DataFrame,
    principal: str,
    actor: int,
    qty: int,
    limit: float,
) -> Acquisition | None:
    if limit <= 0:
        return None
    partners = foreign_builders(tables, actor)
    suppliers = designs.filter(
        pl.col("designer_id").is_in(sorted(partners)), pl.col("cost") * qty <= limit
    )
    design_ids = cast(list[int], suppliers["design_id"].to_list())
    builder_ids = cast(list[int], suppliers["designer_id"].to_list())
    for design, builder in zip(design_ids, builder_ids, strict=True):
        if _productive(countries.filter(pl.col("id") == builder).row(0, named=True)):
            return Acquisition(principal, actor, qty, design=design, builder=builder)
    return None


def choose_order(
    tables: Tables,
    principal: str,
    actor: int,
    category: int,
    kind: int,
    qty: int,
    budget: tuple[float, float],
    *,
    limit_years: float = 2.0,
) -> Acquisition | None:
    """SDK sp2_ai.cpp:1702–1788,1975–2053, using available verified designs."""
    countries = tables["sp2_countries"]
    field = balance_field(countries.columns)
    country = cast(
        dict[str, object], countries.filter(pl.col("id") == actor).row(0, named=True)
    )
    if qty <= 0 or not all(map(isfinite, budget)):
        return None
    balance = country[field] if field else None
    if (
        not isinstance(balance, (int, float))
        or isinstance(balance, bool)
        or not isfinite(balance)
        or reserve_group_id(tables, actor) is None
    ):
        return None
    designs = (
        tables["sp2_unit_designs"]
        .filter(
            pl.col("unit_type_id") == kind,
            pl.col("cost").is_finite(),
            pl.col("cost") > 0,
        )
        .sort("cost", "design_id", descending=[True, False])
    )
    own = designs.filter(pl.col("designer_id").is_in([0, actor]))
    quote = _research_quote(tables, actor, category, kind) if own.is_empty() else None
    own_top_cost = cast(list[float], own["cost"].to_list())[0] if own.height else None
    threshold = (
        own_top_cost if own_top_cost is not None else quote[0] if quote else None
    )
    revenue, expenses = budget
    # The source compares undiscounted prices here. Settlement applies the
    # rebate or partner markup once in the existing authoritative handler.
    room = (revenue * (real32(1.1) + real32(0.15)) - expenses) / real32(0.275)
    limit = real32(max(0.0, room) + max(0.0, float(balance)))
    if threshold is not None and limit > 0:
        used = _used_market_offer(
            tables, countries, designs, principal, actor, qty, threshold, limit
        )
        if used is not None:
            return used
    if queue_full(tables, actor):
        return None
    queue = tables.get("sp2_production_queue")
    if (
        queue is not None
        and queue.filter(
            pl.col("destination_country_id") == actor,
            pl.col("design_id").is_in(designs["design_id"].implode()),
        ).height
    ):
        return None
    partner_order = _foreign_build_order(
        tables, countries, designs, principal, actor, qty, limit
    )
    if partner_order is not None:
        return partner_order
    health = country.get("economic_health")
    gdp = country.get("gdp_value")
    if (
        not _productive(country)
        or not isinstance(health, (int, float))
        or isinstance(health, bool)
        or not isfinite(health)
        or health <= 0
        or not isinstance(gdp, (int, float))
        or isinstance(gdp, bool)
    ):
        return None
    annual = country_military_production_value(float(gdp), float(health))
    ceiling = real32(annual * limit_years / qty)
    if own_top_cost is not None and own_top_cost <= ceiling:
        quote = _research_quote(tables, actor, category, kind)
    return _domestic_order(tables, principal, actor, qty, own, ceiling, quote)


def _strength(tables: Tables, totals: Mapping[int, float], owner: int) -> float:
    allies = active_allies(tables.get("sp2_treaties"), owner)
    return real32(sum(totals.get(cid, 0.0) for cid in sorted({owner, *allies})))


def _actor_wartime_order(
    tables: Tables,
    principal: str,
    actor: int,
    reviews: list[Position],
    wars: pl.DataFrame,
    active: pl.DataFrame,
    budget: tuple[float, float],
) -> Acquisition | None:
    values = valued_units(tables)
    if values is None:
        return None
    totals = force_totals(values).total
    enemies: list[int] = []
    for review in reviews:
        if review.country == actor:
            war = wars.filter(pl.col("war_id") == review.war_id)
            a = cast(list[int], war["master_attacking"].to_list())[0]
            b = cast(list[int], war["master_defending"].to_list())[0]
            enemies.append(b if a == actor else a)
    own = _strength(tables, totals, actor)
    ratio = (
        min(
            5.0,
            real32(max(_strength(tables, totals, enemy) for enemy in enemies) / own),
        )
        if own > 0
        else 5.0
    )
    if ratio <= 1:
        return None
    category = weakest_branch(
        values, actor, active, coastal=not coastal_sites(tables, [actor]).is_empty()
    )
    stock = (
        values.filter(pl.col("owner_id") == actor)
        .group_by("unit_type_id")
        .agg(pl.col("qty").sum())
    )
    kind = needed_type(category, dict(stock.iter_rows()))
    scale = {UNIT_CATEGORY_GROUND: 10, UNIT_CATEGORY_AIR: 5, UNIT_CATEGORY_NAVAL: 1}
    qty = int(real32(ratio * scale[category]))
    return choose_order(tables, principal, actor, category, kind, qty, budget)


def wartime_orders(
    state: GameState, entries: tuple[Position, ...] = ()
) -> Iterator[Acquisition]:
    if not managed_equipment(state):
        return
    due = scheduled_defenders(state)
    reviews = [
        p
        for p in review_positions(state, include_continuing=True)
        if not p.peace and p.country in due
    ]
    reviews.extend(confirmed_entries(state, entries))
    if not reviews:
        return
    tables = state.tables
    countries = tables["sp2_countries"]
    budgets = current_budgets(countries)
    if not budgets:
        return
    active = countries.filter("activated").select("id")
    wars = tables["sp2_wars"]
    for actor in sorted({p.country for p in reviews}):
        principal = foreign_principal(state, actor)
        if not principal or actor not in budgets:
            continue
        # Earlier orders can transfer stock out of another country's reserve.
        order = _actor_wartime_order(
            state.tables, principal, actor, reviews, wars, active, budgets[actor]
        )
        if order:
            yield order
