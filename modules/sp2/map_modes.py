"""SP2 SDK 1.5.7 thematic maps and the existing Thematic_Map_Legend."""

from collections.abc import Callable, Mapping
from math import isfinite
from typing import cast

import polars as pl
from sp2.country_indicators import country_flag, production_modifiers
from sp2.country_labels import country_label
from sp2.map_navigation import focus_location
from sp2.map_text import tr
from sp2.systems.annexation import pending_regions
from sp2.systems.land_routes import access_costs
from sp2.systems.sp2_diplomacy import active_allies
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from src.shared.ui_sdk import Frame, Snapshot

# Client/Source/sp2_background_earth.cpp, thematic submenu 101135.
MODES = {
    "geographic": ("Geographic", ""),
    "empire": ("Empire", "empire"),
    "political": ("Political Control", ""),
    "relations": ("Diplomatic Relations", "relation"),
    "politic_rank": ("Political Strength", "politic_rank"),
    "stability": ("Government Stability", "gvt_stability"),
    "approval": ("Government Approval", "gvt_approval"),
    "population": ("Population", "population"),
    "density": ("Population Density (by region)", "density"),
    "population_growth": ("Population Growth", "population_growth"),
    "economic_rank": ("Economic Strength", "economic_rank"),
    "gdp": ("GDP", "gdp_value"),
    "gdp_growth": ("GDP Growth", "gdp_growth"),
    "balance": ("Resource Balance", "balance"),
    "hdi": ("Human Development", "human_development"),
    "military_rank": ("Military Strength", "military_rank"),
    "nuclear": ("Nuclear Strength", "nuclear"),
}
RGB = tuple[int, int, int]
RGBA = tuple[int, int, int, int]
RESOURCE_MODES = {"production." + key: key for key in SP2_RESOURCE_PREFIXES}
PRODUCTION_MENU = "map.thematic.production"


def rank_color(fraction: float) -> RGB:
    # sp2_constants.h:1120-1121 and Client/Source/sp2_general_event_handler.cpp:405.
    return round(255 * fraction), 0, round(255 * (1 - fraction))


GRADIENT = tuple(rank_color(i / 31) for i in range(31, -1, -1))
COHORTS = ("population_15", "population_15_65", "population_65")
SELECTED_COLOR = (242, 226, 186)

# SDK Client/Include/sp2_thematic_map_legend_window.h:35–59.
_ALLY = (121, 149, 175)
_CONTROLLED = (129, 185, 117)
_ENEMY = (142, 28, 37)
_MILITARY = (213, 129, 62)
_POLITICAL = (218, 220, 97)
_TAKEN_BY = (26, 69, 88)
_TAKEN_FROM = (68, 5, 5)
_ACCESS = (129, 195, 194)


def _empire(state: Snapshot, selected: int) -> tuple[dict[int, RGBA], tuple[int, ...]]:
    # SDK sp2_data_access_layer.cpp:1453–1519 gives control precedence over diplomacy.
    pending = pending_regions(state.tables)
    treaties = state.tables.get("sp2_treaties")
    allies = active_allies(treaties, selected)
    access = access_costs(selected, treaties, state.tables.get("sp2_wars"))
    visible = {selected}
    colors: dict[int, RGBA] = {}
    for rid, owner, military in (
        state.tables["sp2_territories"]
        .select("id", "country_id", "military_owner_id")
        .iter_rows()
    ):
        color = None
        if owner is None or military is None:
            colors[rid] = (0, 0, 0, 0)
            continue
        if owner == selected and military == selected:
            color = _CONTROLLED
        elif military == selected:
            color = _TAKEN_BY if rid in pending else _MILITARY
        elif owner == selected:
            color = _TAKEN_FROM if rid in pending else _POLITICAL
        elif access.get(owner) == 10:
            color = _ENEMY
        elif owner in allies:
            color = _ALLY
            visible.add(owner)
        elif access.get(owner) == 2:
            color = _ACCESS
        # OpenPower's lookup texture reserves 255 for selected regions.
        # Use the same base alpha as RGB overlays in TextureManager.
        colors[rid] = (*color, 200) if color else (0, 0, 0, 0)
    return colors, tuple(sorted(visible))


def relation_color(value: float) -> RGB:
    # SDK Client/Source/sp2_general_event_handler.cpp:375-398.
    weight = min(1.0, abs(value) / 100)
    end = (0.32, 0.804, 0.268) if value >= 0 else (0.8, 0.0, 0.0)
    return tuple(
        round(255 * (neutral * (1 - weight) + channel * weight))
        for neutral, channel in zip((1.0, 1.0, 0.5), end, strict=True)
    )


RELATION_GRADIENT = tuple(relation_color(i * 5) for i in range(20, -21, -1))


def _resource_choices(state: Snapshot) -> dict[str, str]:
    regions = state.tables.get("sp2_territories")
    countries = state.tables.get("sp2_countries")
    resources = state.tables.get("sp2_country_resources")
    if (
        regions is None
        or not {"id", "country_id", "military_owner_id", "resource_production"}
        <= set(regions.columns)
        or regions["resource_production"].null_count() == regions.height
        or countries is None
        or not {"id", "production_factor"} <= set(countries.columns)
        or resources is None
        or "id" not in resources
    ):
        return {}
    labels = state.globals.get("sp2_resource_labels", {})
    return {
        mode: labels.get(key, key.replace("_", " ").title())
        for mode, key in RESOURCE_MODES.items()
        if key + "_export_desired" in resources
    }


def _production(state: Snapshot, key: str) -> pl.DataFrame:
    # SDK Server/Source/sp2_general_event_handler.cpp:251–282. Occupied
    # regions participate with zero, while the legend uses national caches.
    regions = state.tables["sp2_territories"]
    factors = production_modifiers(state.tables["sp2_countries"])
    raw = pl.col("resource_production").list.get(
        SP2_RESOURCE_PREFIXES.index(key), null_on_oob=True
    )
    controlled = (pl.col("country_id") > 0) & (
        pl.col("country_id") == pl.col("military_owner_id")
    )
    return (
        regions.join(factors, left_on="country_id", right_on="id", how="left")
        .select(
            "id",
            pl.when(controlled)
            .then(raw * pl.col("_factor"))
            .otherwise(0.0)
            .alias("total"),
        )
        .filter(pl.col("total").is_finite())
    )


def _available(state: Snapshot, field: str) -> bool:
    if field == "nuclear":
        required = {
            "sp2_missiles": {"country_id", "design_id", "quantity", "from_sub"},
            "sp2_unit_designs": {"design_id", "unit_type_id", "missile_damage"},
            "sp2_unit_type_characteristics": {
                "unit_type_id",
                "level",
                "missile_damage",
            },
            "sp2_countries": {"id", "activated"},
        }
        return all(
            (table := state.tables.get(name)) is not None
            and not table.is_empty()
            and fields.issubset(table.columns)
            for name, fields in required.items()
        )
    if field == "empire":
        regions = state.tables.get("sp2_territories")
        return (
            regions is not None
            and {"id", "country_id", "military_owner_id"} <= set(regions.columns)
            and regions["military_owner_id"].null_count() < regions.height
        )
    if field in RESOURCE_MODES:
        return field in _resource_choices(state)
    if field == "balance":
        resources = state.tables.get("sp2_country_resources")
        countries = state.tables.get("sp2_countries")
        return (
            resources is not None
            and "id" in resources
            and countries is not None
            and "id" in countries
            and all(
                key + suffix in resources
                for key in SP2_RESOURCE_PREFIXES
                for suffix in ("_export_desired", "_import_desired")
            )
        )
    if field == "population_growth":
        countries = state.tables.get("sp2_countries")
        return countries is not None and {"id", "birth_rate", "death_rate"} <= set(
            countries.columns
        )
    if field in ("population", "density"):
        regions = state.tables.get("sp2_territories")
        required = {"id", "country_id", *COHORTS}
        if field == "density":
            required.update(("area_land", "area_total"))
        return regions is not None and required <= set(regions.columns)
    if field == "relation":
        pairs = state.tables.get("sp2_relations")
        return (
            pairs is not None
            and not pairs.is_empty()
            and {"country_a", "country_b", "relation"} <= set(pairs.columns)
        )
    countries = state.tables.get("sp2_countries")
    return not field or (countries is not None and field in countries)


def _population(state: Snapshot) -> pl.DataFrame:
    # SDK Server/Source/sp2_general_event_handler.cpp:132-144 ranks regions
    # for painting but sends the corresponding national totals to the legend.
    regions = state.tables["sp2_territories"]
    valid = pl.all_horizontal(pl.col(COHORTS).is_not_null() & (pl.col(COHORTS) >= 0))
    return regions.select(
        "id",
        "country_id",
        pl.when(valid)
        .then(pl.sum_horizontal(pl.col(COHORTS).cast(pl.Int64)))
        .alias("total"),
    )


def _ranked_colors(ranking: tuple[int, ...]) -> dict[int, RGB]:
    return {
        item: rank_color(1 - index / len(ranking)) for index, item in enumerate(ranking)
    }


def _density(state: Snapshot, *, legend: bool) -> pl.DataFrame:
    # SDK sp2_general_event_handler.cpp:145–170 divides by land on the globe,
    # but averages population / total area per political region for the legend.
    area = "area_total" if legend else "area_land"
    values = _population(state).with_columns(state.tables["sp2_territories"][area])
    return values.with_columns(
        pl.when(pl.col(area).is_finite() & (pl.col(area) > 0))
        .then(pl.col("total") / pl.col(area).cast(pl.Float64))
        .alias("total")
    )


def _nuclear_ranking(state: Snapshot) -> tuple[int, ...]:
    # SDK sp2_general_event_handler.cpp:216–230 weights both rosters by
    # quantity. Megatons() has no SDK body. Both BYOD design types use the
    # same damage scale, so rank by that characteristic without claiming Mt.
    if not _available(state, "nuclear"):
        return ()
    missiles = state.tables["sp2_missiles"]
    designs = state.tables["sp2_unit_designs"].select(
        "design_id", "unit_type_id", pl.col("missile_damage").alias("level")
    )
    values = state.tables["sp2_unit_type_characteristics"].select(
        "unit_type_id", "level", "missile_damage"
    )
    active = state.tables["sp2_countries"].filter(pl.col("activated"))["id"]
    roster = missiles.filter(pl.col("country_id").is_in(active.implode()))
    if roster.is_empty() or not (roster["quantity"] > 0).fill_null(False).all():
        return ()
    stacks = roster.group_by("country_id", "design_id", "from_sub").agg(
        pl.col("quantity").sum()
    )
    weighted = stacks.join(designs, on="design_id", how="left").join(
        values, on=["unit_type_id", "level"], how="left"
    )
    damage = pl.col("missile_damage")
    expected = pl.when(pl.col("from_sub") == 1).then(18).otherwise(20)
    valid = (pl.col("unit_type_id") == expected) & damage.is_finite() & (damage > 0)
    if (
        weighted.height != stacks.height
        or not weighted.select(valid.fill_null(False).all()).item()
    ):
        return ()
    totals = weighted.group_by("country_id").agg(
        (damage * pl.col("quantity")).sum().alias("score")
    )
    return tuple(totals.sort(["score", "country_id"], descending=True)["country_id"])


def _population_growth_ranking(state: Snapshot) -> tuple[int, ...]:
    """SDK 101119 CountryPopulationGrowth: net annual birth - death + open migration."""
    if not _available(state, "population_growth"):
        return ()
    countries = state.tables["sp2_countries"]
    if "activated" in countries.columns:
        countries = countries.filter(country_flag(countries, "activated", missing=True))
    immig = (
        pl.when(country_flag(countries, "immigration_closed"))
        .then(0.0)
        .otherwise(pl.col("immigration_level").cast(pl.Float64).fill_null(0.0))
        if "immigration_level" in countries.columns
        else pl.lit(0.0)
    )
    emig = (
        pl.when(country_flag(countries, "emigration_closed"))
        .then(0.0)
        .otherwise(pl.col("emigration_level").cast(pl.Float64).fill_null(0.0))
        if "emigration_level" in countries.columns
        else pl.lit(0.0)
    )
    growth = (
        pl.col("birth_rate").cast(pl.Float64)
        - pl.col("death_rate").cast(pl.Float64)
        + immig
        - emig
    )
    totals = countries.select("id", growth.alias("value")).filter(
        pl.col("value").is_finite()
    )
    return tuple(totals.sort(["value", "id"], descending=True)["id"])


def _resource_or_balance_ranking(state: Snapshot, field: str) -> tuple[int, ...]:
    if not _available(state, field):
        return ()
    if field == "balance":
        # SDK sp2_general_event_handler.cpp:203–209 compares domestic
        # supply with need, before realized imports and exports.
        value = sum(
            (
                pl.col(key + "_export_desired") - pl.col(key + "_import_desired")
                for key in SP2_RESOURCE_PREFIXES
            ),
            pl.lit(0.0),
        )
    else:
        value = pl.col(RESOURCE_MODES[field] + "_export_desired")
    countries = state.tables["sp2_countries"]
    active = countries.filter(country_flag(countries, "activated", missing=True))
    totals = state.tables["sp2_country_resources"].select("id", value.alias("value"))
    return tuple(
        totals.join(active.select("id"), on="id", how="semi")
        .filter(pl.col("value").is_finite() & (pl.col("value") != -1))
        .sort(["value", "id"], descending=True)["id"]
    )


def _demographic_ranking(state: Snapshot, field: str) -> tuple[int, ...]:
    if not _available(state, field):
        return ()
    values = _density(state, legend=True) if field == "density" else _population(state)
    aggregate = pl.col("total").mean() if field == "density" else pl.col("total").sum()
    totals = values.group_by("country_id").agg(
        pl.when(pl.col("total").is_not_null().all()).then(aggregate).alias("value")
    )
    return tuple(
        totals.drop_nulls().sort(["value", "country_id"], descending=True)["country_id"]
    )


def country_ranking(state: Snapshot, field: str) -> tuple[int, ...]:
    if field == "nuclear":
        return _nuclear_ranking(state)
    if field == "population_growth":
        return _population_growth_ranking(state)
    if field in RESOURCE_MODES or field == "balance":
        return _resource_or_balance_ranking(state, field)
    if field in ("population", "density"):
        return _demographic_ranking(state, field)
    countries = state.tables.get("sp2_countries")
    if countries is None or not {"id", field} <= set(countries.columns):
        return ()
    if "activated" in countries:
        countries = countries.filter(pl.col("activated"))
    # Server/Source/sp2_general_event_handler.cpp:285-311 ranks the sorted
    # values, excluding -1. Equal values enter the SDK multimap in country order.
    inverse = field.endswith("_rank")
    pairs = [
        (-value if inverse else value, cid)
        for cid, value in countries.select("id", field).iter_rows()
        if type(value) in (int, float)
        and isfinite(value)
        and value != -1
        and (not inverse or value > 0)
    ]
    return tuple(cid for _, cid in sorted(pairs, reverse=True))


def _relations(state: Snapshot, selected: int) -> dict[int, float]:
    relations = state.tables.get("sp2_relations")
    if relations is None or not {"country_a", "country_b", "relation"} <= set(
        relations.columns
    ):
        return {}
    matches = relations.filter(
        (pl.col("country_a") == selected) | (pl.col("country_b") == selected)
    )
    return {
        b if a == selected else a: value
        for a, b, value in matches.select(
            "country_a", "country_b", "relation"
        ).iter_rows()
        if value is not None and isfinite(value)
    }


class ThematicMaps:
    def __init__(self, political: Callable[[Snapshot], dict[int, RGB]]) -> None:
        self.political = political
        self.mode = "political"
        self._selected: int | None = None
        self._snapshot: Snapshot | None = None
        self._legend_key: tuple[str, int] | None = None
        self._rows: tuple[tuple[str, str, str, float | None, bool], ...] = ()

    def globe_time(self, state: Snapshot) -> float | None:
        """Keep statistical palettes independent of time and match the visible HUD clock."""
        if self.mode not in ("geographic", "political"):
            return None
        pending = state.globals.get("sp2_pending_minutes", 0)
        minutes = pending if type(pending) is int and 0 <= pending < 1440 else 0
        return (state.time.total_minutes + minutes) / 1440.0

    def overlay_key(self) -> tuple[str, int | None]:
        return self.mode, self._selected if self.mode in (
            "relations",
            "empire",
        ) else None

    def inspected_country(self) -> int | None:
        return self._selected

    def menu(self, state: Snapshot, frame: Frame) -> None:
        resources = _resource_choices(state)
        labels = state.globals.get("sp2_resource_map_labels", {})
        items = []
        children = {}
        for key, (title, field) in MODES.items():
            # A legacy checkpoint may have the column but no usable observations yet.
            if key in ("gdp_growth", "nuclear") and not country_ranking(state, field):
                continue
            if key == "hdi" and resources:
                # SDK sp2_background_earth.cpp:3977–4008 inserts this before HDI.
                items.append(
                    (
                        PRODUCTION_MENU,
                        labels.get("menu", "Resource Production (by region)"),
                    )
                )
                children[PRODUCTION_MENU] = tuple(
                    ("map.thematic." + mode, name) for mode, name in resources.items()
                )
            if _available(state, field):
                items.append(("map.thematic." + key, tr(frame, title)))
        choice = frame.ui.submenu(
            tr(frame, "Thematic Maps"),
            tuple(items),
            test_id="map.thematic",
            selected="map.thematic." + self.mode,
            children=children,
        )
        if choice and choice.startswith("map.thematic."):
            mode = choice.removeprefix("map.thematic.")
            if mode in resources or (mode in MODES and choice in dict(items)):
                self.mode = mode

    def _regional_palette(self, state: Snapshot) -> dict[int, RGB]:
        if self.mode == "population":
            regional = _population(state)
        elif self.mode == "density":
            regional = _density(state, legend=False)
        else:
            regional = _production(state, RESOURCE_MODES[self.mode])
        regions = regional.drop_nulls().sort(["total", "id"], descending=True)
        return _ranked_colors(tuple(regions["id"]))

    def _country_palette(self, state: Snapshot, field: str) -> dict[int, RGB]:
        if self.mode == "relations":
            selected = self._selected or cast(
                int, state.globals["sp2_player_country_id"]
            )
            palette = {
                cid: relation_color(v) for cid, v in _relations(state, selected).items()
            }
            palette[selected] = SELECTED_COLOR
            return palette
        return _ranked_colors(country_ranking(state, field))

    def colors(self, state: Snapshot) -> dict[int, RGB] | dict[int, RGBA]:
        if self.mode == "geographic":
            # An empty overlay would invalidate picking. Zero alpha reveals
            # the BYOD terrain while retaining the complete region lookup.
            return dict.fromkeys(state.tables["sp2_territories"]["id"], (0, 0, 0, 0))
        field = self.mode if self.mode in RESOURCE_MODES else MODES[self.mode][1]
        if not _available(state, field):
            return self.political(state)
        if self.mode == "empire":
            selected = self._selected or state.globals["sp2_player_country_id"]
            return _empire(state, selected)[0]
        if self.mode == "nuclear":
            palette = _ranked_colors(country_ranking(state, field))
            # The SDK paints the -1 sentinel transparent for unranked owners.
            return {
                rid: (*palette[owner], 200) if owner in palette else (0, 0, 0, 0)
                for rid, owner in state.tables["sp2_territories"]
                .select("id", "country_id")
                .iter_rows()
            }
        result = self.political(state)
        if self.mode in ("population", "density") or self.mode in RESOURCE_MODES:
            result.update(self._regional_palette(state))
        elif self.mode != "political":
            palette = self._country_palette(state, field)
            for region, owner in (
                state.tables["sp2_territories"].select("id", "country_id").iter_rows()
            ):
                if owner in palette:
                    result[region] = palette[owner]
        return result

    def _legend_spec(self, state: Snapshot) -> tuple[str, str] | None:
        if self.mode in ("geographic", "political"):
            return None
        if self.mode in RESOURCE_MODES:
            name = _resource_choices(state).get(self.mode)
            if not name:
                return None
            raw_labels = state.globals.get("sp2_resource_map_labels")
            labels = (
                cast(Mapping[str, str], raw_labels)
                if isinstance(raw_labels, Mapping)
                else {}
            )
            return labels.get("legend", "Resource: ") + name, self.mode
        title, field = MODES[self.mode]
        if self.mode == "nuclear":
            title += " (est.)"
        return (title, field) if _available(state, field) else None

    def _build_legend_rows(
        self, state: Snapshot, field: str, selected: int
    ) -> tuple[tuple[str, str, str, float | None, bool], ...]:
        relations = _relations(state, selected)
        if self.mode == "empire":
            _, ranking = _empire(state, selected)
        elif self.mode == "relations":
            # SDK uses 101 as a sorting sentinel only. Never publish a
            # self-relation or fill in an absent bilateral observation.
            ranking = (
                selected,
                *sorted(relations, key=lambda cid: (relations[cid], cid), reverse=True),
            )
        else:
            ranking = country_ranking(state, field)
        rows = []
        for cid in ranking:
            label = country_label(state, cid)
            name, sep, code = label.rpartition(" (")
            short = code[:-1] if sep and code.endswith(")") else str(cid)
            rows.append(
                (str(cid), short, name or label, relations.get(cid), cid == selected)
            )
        return tuple(rows)

    def legend(self, state: Snapshot, frame: Frame, selected: int) -> None:
        self._selected = selected
        spec = self._legend_spec(state)
        if spec is None:
            return
        title, field = spec
        title = tr(frame, title)

        def caption(text: str) -> str:
            return tr(frame, text)

        key = (field, selected)
        if state is not self._snapshot or key != self._legend_key:
            self._rows = self._build_legend_rows(state, field, selected)
            self._snapshot = state
            self._legend_key = key
        if self.mode == "empire":
            clicked = frame.ui.ranked_legend(
                title,
                self._rows,
                (_ALLY, _CONTROLLED, _ENEMY),
                (tr(frame, "ALLY"), tr(frame, "SELECTED"), tr(frame, "ENEMY")),
                translate=caption,
            )
        elif self.mode == "relations":
            clicked = frame.ui.ranked_legend(
                title, self._rows, RELATION_GRADIENT, (tr(frame, "GOOD"), tr(frame, "BAD")),
                translate=caption,
            )
        else:
            clicked = frame.ui.ranked_legend(title, self._rows, GRADIENT, translate=caption)
        if clicked is not None and any(row[0] == clicked for row in self._rows):
            frame.select_target(
                clicked, clicked == str(state.globals["sp2_player_country_id"])
            )
            focus_location(state, frame, country=int(clicked))
