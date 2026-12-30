"""Vectorized Polars domestic political simulation for OpenPower-SP2.

Verified against SDK 1.5.7 Server/Source/sp2_world_behavior.cpp & sp2_constants.h:
- Global IterateChangingVariables (L2744-2850): converges gvt_stability (730d),
  gvt_approval (180d), and corruption_level (1095d; faster downward via
  c_pGvtTypeCorruptionModifier[gvt_type]) across all active countries, and evaluates
  anarchy transitions (lower 0.10 - law_bonus, upper 0.20 - law_bonus).
- Per-country CountryIterate passes (L1707-1720, after IterateDemand & Iterate_Production):
  * Iterate_Pop_15_65_Unemployed (L1100)
  * Iterate_Human_Development (L1157-1201)
  * Iterate_Pop_In_Poverty (L1401-1452)
  * Iterate_Corruption_Expected (L1369-1399)
  * Iterate_Gvt_Stability_Expected (L1203-1297)
  * Iterate_Gvt_Approval_Expected (L574-744)
- IterateForElections (L2853-2877): triggers 4-year election cycle for SinglePartyDemocracy (8)
  and MultiPartyDemocracy (9).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import isfinite
from typing import Any, ClassVar, cast

import numpy as np
import polars as pl
from sp2.calendar_dates import next_election_day
from sp2.capital_location import capital_position
from sp2.treasury import refresh_income_tax
from src.shared.state import GAME_EPOCH, GameState
from src.shared.system_interfaces import (
    ICheckpointedSystem,
    ISystem,
    SystemAccess,
    SystemPhase,
)
from src.shared.system_state import (
    SYSTEM_STATE_CHECKPOINT,
    export_declared_checkpoint_state,
)

DAYS_PER_YEAR = 365.0
APPROVAL_ITERATION_PERIOD = 180.0
STABILITY_ITERATION_PERIOD = 730.0
CORRUPTION_ITERATION_PERIOD = 1095.0
INFLATION_ITERATION_PERIOD = 120.0

ANARCHY_LOWER_LIMIT = 0.10
ANARCHY_HIGHER_LIMIT = 0.20
FREEDOM_SPEECH_STABILITY_BONUS = 0.02
FREEDOM_DEMO_STABILITY_BONUS = 0.03

GVT_ANARCHY = 1
GVT_THEOCRACY = 4
GVT_SINGLE_PARTY_DEMOCRACY = 8
GVT_MULTI_PARTY_DEMOCRACY = 9

# Verified against SDK 1.5.7 sp2_constants.h L906-918 (indexed by EGovernmentType 0..9).
GVT_TYPE_CORRUPTION_MODIFIER: tuple[float, ...] = (
    0.0,  # 0: unused
    2.0,  # 1: Anarchy
    0.0,  # 2: Conquered
    0.0,  # 3: Protectorate
    0.4,  # 4: Theocracy
    1.0,  # 5: MilitaryDictatorship
    0.6,  # 6: Monarchy
    0.5,  # 7: Communist
    0.75,  # 8: SinglePartyDemocracy
    0.2,  # 9: MultiPartyDemocracy
)


def human_development_factor(hdi: float) -> float:
    """SDK FindHumanDevelopmentFactor (sp2_world_behavior.cpp L3842-3860)."""
    if hdi > 0.94:
        return 1.0
    if hdi > 0.75:
        return ((hdi - 0.75) / (0.94 - 0.75)) * 0.5 + 0.5
    if hdi > 0.30:
        return ((hdi - 0.30) / (0.75 - 0.30)) * 0.5
    return 0.0


def economic_health(infrastructure: float, hdi: float, rate: float) -> float:
    """SDK FindEconomicHealth (sp2_world_behavior.cpp:4216–4249)."""
    rate_factor = (0.2 - rate) / 0.18 * 0.5 if rate > 0.02 else 1.0 - 25.0 * rate
    return (
        0.4 * infrastructure + 0.25 * rate_factor + 0.35 * human_development_factor(hdi)
    )


def tax_budget_factor(
    personal_income_tax: float,
    edu_ratio: float,
    env_ratio: float,
    hc_ratio: float,
    tel_ratio: float,
    infra_ratio: float,
) -> float:
    """SDK FindTaxBudgetFactor (sp2_world_behavior.cpp L4138-4156)."""
    expected_avg = max(0.0, 2.0 * personal_income_tax - 0.2)
    if expected_avg == 0.0:
        return 1.0
    avg_expenses = (edu_ratio + env_ratio + hc_ratio + tel_ratio + infra_ratio) / 5.0
    return min(1.0, avg_expenses / expected_avg)


def imf_receiving_factor(imf_revenue: float, gdp_value: float) -> float:
    """SDK FindIMFReceivingFactor (sp2_world_behavior.cpp L3929-3951)."""
    ratio = (imf_revenue / gdp_value) if gdp_value != 0.0 else 0.0
    if ratio > 1.0:
        return 0.0
    if ratio > 0.01:
        return 0.5 - ((ratio - 0.01) / (1.0 - 0.01)) * 0.5
    if ratio > 0.0:
        return (0.5 - (ratio / 0.01) * 0.5) + 0.5
    return 1.0


def gdp_population_factor(gdp_value: float, pop_pol_ctrl: int) -> float:
    """SDK FindGDPPopulationFactor (sp2_world_behavior.cpp L3868-3889)."""
    ratio = (gdp_value / float(pop_pol_ctrl)) if pop_pol_ctrl > 0 else 0.0
    if ratio > 35000.0:
        return 1.0
    if ratio > 10000.0:
        return ((ratio - 10000.0) / (35000.0 - 10000.0)) * 0.5 + 0.5
    if ratio > 1000.0:
        return ((ratio - 1000.0) / (10000.0 - 1000.0)) * 0.5
    return 0.0


def unemployment_factor(unemp: float) -> float:
    """SDK FindUnemploymentFactor (sp2_world_behavior.cpp L4016-4035)."""
    if unemp > 0.4:
        return 0.0
    if unemp > 0.1:
        return 0.5 - ((unemp - 0.1) / (0.4 - 0.1)) * 0.5
    if unemp > 0.0:
        return (0.5 - (unemp / 0.1) * 0.5) + 0.5
    return 1.0


def population_density_factor(population: int, area_total: float) -> float:
    """SDK FindPopulationDensityFactor (sp2_world_behavior.cpp L4285-4304)."""
    if area_total <= 0.0:
        return 1.0
    ratio = float(population) / area_total
    if ratio > 1000.0:
        return 0.0
    if ratio > 114.0:
        return 0.5 - ((ratio - 114.0) / (1000.0 - 114.0)) * 0.5
    if ratio > 1.0:
        return (0.5 - ((ratio - 1.0) / (114.0 - 1.0)) * 0.5) + 0.5
    return 1.0


def compute_corruption_expected(
    gov_ratio: float,
    hdi: float,
    imf_revenue: float,
    gdp_value: float,
    personal_income_tax: float,
    edu_ratio: float,
    env_ratio: float,
    hc_ratio: float,
    tel_ratio: float,
    infra_ratio: float,
) -> float:
    """SDK Iterate_Corruption_Expected (sp2_world_behavior.cpp L1369-1399)."""
    res = (
        (1.0 - gov_ratio) * 0.6
        + (1.0 - imf_receiving_factor(imf_revenue, gdp_value)) * 0.1
        + (1.0 - human_development_factor(hdi)) * 0.35
        + (
            1.0
            - tax_budget_factor(
                personal_income_tax,
                edu_ratio,
                env_ratio,
                hc_ratio,
                tel_ratio,
                infra_ratio,
            )
        )
        * 0.45
    )
    if res <= 0.25:
        return 0.0
    if res > 1.25:
        return 1.0
    return res - 0.25


def evaluate_anarchy_transition(
    gvt_type: int,
    stability: float,
    stability_expected: float,
    freedom_of_speech: bool,
    freedom_of_demonstration: bool,
    leader_party_gvt_type: int = GVT_MULTI_PARTY_DEMOCRACY,
) -> int:
    """SDK IterateChangingVariables anarchy transition (sp2_world_behavior.cpp L2792-2808)."""
    bonus = 0.0
    if not freedom_of_speech:
        bonus += FREEDOM_SPEECH_STABILITY_BONUS
    if not freedom_of_demonstration:
        bonus += FREEDOM_DEMO_STABILITY_BONUS
    if gvt_type == GVT_ANARCHY and stability > (ANARCHY_HIGHER_LIMIT - bonus):
        return int(leader_party_gvt_type)
    if (
        gvt_type != GVT_ANARCHY
        and stability < (ANARCHY_LOWER_LIMIT - bonus)
        and stability_expected < (ANARCHY_LOWER_LIMIT - bonus)
    ):
        return GVT_ANARCHY
    return int(gvt_type)


def _bool_list(df: pl.DataFrame, col: str, default: bool) -> list[bool]:
    """Read a boolean column supporting Polars Boolean, numeric flags, and Firebird CHAR(1) 'T'/'F'."""
    if col not in df.columns:
        return [default] * df.height
    s = df[col]
    if s.dtype == pl.Boolean:
        return [bool(v) if v is not None else default for v in s.to_list()]
    if s.dtype.is_numeric():
        return [bool(v != 0) if v is not None else default for v in s.to_list()]
    return [
        str(v).strip().upper() in ("T", "TRUE", "1", "Y") if v is not None else default
        for v in s.to_list()
    ]


class SP2PoliticsSystem(ISystem, ICheckpointedSystem):
    """Authoritative SP2 domestic politics: IterateChangingVariables + CountryIterate political passes."""

    access = SystemAccess(
        reads=frozenset(
            {
                "sp2_countries",
                "sp2_country_resources",
                "sp2_parties",
                "sp2_election_history",
                "sp2_cities",
                "sp2_regions",
            }
        ),
        writes=frozenset({"sp2_countries", "sp2_parties", "sp2_election_history"}),
        handles=frozenset(),
        phase=SystemPhase.POLITICS,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "last_changing_vars_day": SYSTEM_STATE_CHECKPOINT,
        "total_political_iterations": SYSTEM_STATE_CHECKPOINT,
    }

    def __init__(self) -> None:
        self.last_changing_vars_day: float = 0.0
        self.total_political_iterations: int = 0

    @property
    def id(self) -> str:
        return "sp2.politics"

    @property
    def dependencies(self) -> list[str]:
        return [
            "sp2.clock",
            "sp2.scheduler",
            "sp2.rankings",
            "sp2.market",
            "sp2.imf",
            "sp2.budget",
            "sp2.migration",
            "sp2.demographics",
            "sp2.country_economy",
        ]

    def export_persistent_state(self) -> dict[str, Any]:
        return export_declared_checkpoint_state(self)

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.last_changing_vars_day = float(
            data.get("last_changing_vars_day", 0.0) or 0.0
        )
        self.total_political_iterations = int(
            data.get("total_political_iterations", 0) or 0
        )

    def update(self, state: GameState, delta_time: float) -> None:
        if state.time.is_paused:
            return
        countries = state.tables.get("sp2_countries")
        if countries is None or countries.is_empty() or "id" not in countries.columns:
            return

        # 1. Global IterateChangingVariables (L2744-2850): converge stability, approval, corruption, inflation.
        cur_day = float(state.globals.get("sp2_game_time_days", 0.0))
        scheduled: list[tuple[int, float]] = list(
            cast(
                Sequence[tuple[int, float]],
                state.globals.get("sp2_scheduled_countries", ()),
            )
        )
        if cur_day <= 0.0 and scheduled:
            cur_day = max(t for _, t in scheduled)
        # Imported indicators already include convergence through the capture.
        if self.last_changing_vars_day == 0.0:
            self.last_changing_vars_day = state.globals.pop("sp2_politics_epoch", 0.0)
        dt_global = max(0.0, cur_day - self.last_changing_vars_day)

        countries, advanced_changing = _apply_changing_variables(countries, dt_global)
        if advanced_changing:
            self.last_changing_vars_day = cur_day

        # 2. Per-country CountryIterate political passes (L1707-1720): Poverty & Corruption_Expected
        raw_elapsed = cast(
            Mapping[str, float], state.globals.get("sp2_last_country_elapsed_days", {})
        )
        elapsed_map: dict[int, float] = {
            int(k): float(v) for k, v in raw_elapsed.items()
        }
        if not elapsed_map and scheduled:
            for cid, iter_time in scheduled:
                elapsed_map[int(cid)] = elapsed_map.get(int(cid), 0.0) + max(
                    0.0, float(iter_time)
                )

        if elapsed_map:
            self.total_political_iterations += len(elapsed_map)
            countries = _apply_country_political_passes(state, countries, elapsed_map)

        state.update_table("sp2_countries", countries)

        _run_elections(state, countries, cur_day)


def _apply_changing_variables(
    countries: pl.DataFrame, dt_global: float
) -> tuple[pl.DataFrame, bool]:
    """Batch IterateChangingVariables (inflation, stability, approval, corruption, anarchy)."""
    if dt_global <= 0.0:
        return countries, False
    cols = set(countries.columns)
    updates: list[pl.Expr | pl.Series] = []

    if {"inflation_level", "inflation_expected"}.issubset(cols):
        active = pl.col("activated") if "activated" in cols else pl.lit(True)
        prior = pl.col("inflation_level")
        target = pl.col("inflation_expected")
        fraction = min(1.0, dt_global / INFLATION_ITERATION_PERIOD)
        updates.append(
            pl.when(active & target.is_not_null())
            .then((prior + (target - prior) * fraction).cast(pl.Float32))
            .otherwise(prior)
            .cast(countries.schema["inflation_level"])
            .alias("inflation_level")
        )

    if {
        "gvt_stability",
        "gvt_stability_expected",
        "gvt_approval",
        "gvt_approval_expected",
        "corruption_level",
        "corruption_level_expected",
    }.issubset(cols):
        mod_stab = min(1.0, dt_global / STABILITY_ITERATION_PERIOD)
        mod_appr = min(1.0, dt_global / APPROVAL_ITERATION_PERIOD)
        gvt_types = (
            cast(
                list[int],
                countries["gvt_type"]
                .cast(pl.Int64)
                .fill_null(GVT_MULTI_PARTY_DEMOCRACY)
                .to_list(),
            )
            if "gvt_type" in cols
            else [GVT_MULTI_PARTY_DEMOCRACY] * countries.height
        )
        activated = _bool_list(countries, "activated", True)
        stabs = cast(
            list[float],
            countries["gvt_stability"].cast(pl.Float64).fill_null(0.5).to_list(),
        )
        stabs_e = cast(
            list[float],
            countries["gvt_stability_expected"]
            .cast(pl.Float64)
            .fill_null(0.5)
            .to_list(),
        )
        apprs = cast(
            list[float],
            countries["gvt_approval"].cast(pl.Float64).fill_null(0.5).to_list(),
        )
        apprs_e = cast(
            list[float],
            countries["gvt_approval_expected"]
            .cast(pl.Float64)
            .fill_null(0.5)
            .to_list(),
        )
        corrs = cast(
            list[float],
            countries["corruption_level"].cast(pl.Float64).fill_null(0.0).to_list(),
        )
        corrs_e = cast(
            list[float],
            countries["corruption_level_expected"]
            .cast(pl.Float64)
            .fill_null(0.0)
            .to_list(),
        )
        speech = _bool_list(countries, "freedom_of_speech", True)
        demo = _bool_list(countries, "freedom_of_demonstration", True)

        new_stab: list[float] = []
        new_appr: list[float] = []
        new_corr: list[float] = []
        new_gvt: list[int] = []
        for i in range(countries.height):
            if not activated[i]:
                new_stab.append(stabs[i])
                new_appr.append(apprs[i])
                new_corr.append(corrs[i])
                new_gvt.append(gvt_types[i])
                continue
            s = stabs[i] + (stabs_e[i] - stabs[i]) * mod_stab
            a = apprs[i] + (apprs_e[i] - apprs[i]) * mod_appr
            gt = gvt_types[i]
            gmod = (
                GVT_TYPE_CORRUPTION_MODIFIER[gt]
                if 0 <= gt < len(GVT_TYPE_CORRUPTION_MODIFIER)
                else 0.5
            )
            if corrs_e[i] < corrs[i]:
                mod_c = min(1.0, dt_global / (CORRUPTION_ITERATION_PERIOD * gmod + 1.0))
            else:
                mod_c = min(1.0, dt_global / CORRUPTION_ITERATION_PERIOD)
            c = corrs[i] + (corrs_e[i] - corrs[i]) * mod_c
            gt_next = evaluate_anarchy_transition(gt, s, stabs_e[i], speech[i], demo[i])
            new_stab.append(max(0.0, min(1.0, s)))
            new_appr.append(max(0.0, min(1.0, a)))
            new_corr.append(max(0.0, min(1.0, c)))
            new_gvt.append(gt_next)

        updates.extend(
            [
                pl.Series("gvt_stability", new_stab, dtype=pl.Float64),
                pl.Series("gvt_approval", new_appr, dtype=pl.Float64),
                pl.Series("corruption_level", new_corr, dtype=pl.Float64),
            ]
        )
        if "gvt_type" in cols:
            updates.append(pl.Series("gvt_type", new_gvt, dtype=pl.Int64))

    if not updates:
        return countries, False
    return countries.with_columns(updates), True


def _slice_resource_groups(
    res_tbl: pl.DataFrame,
    fields: set[str],
    due_row_idxs: list[int],
    suffix_cols: list[list[str]],
    size: int,
) -> list[np.ndarray]:
    if all(c in fields for grp in suffix_cols for c in grp):
        flat_cols = [c for grp in suffix_cols for c in grp]
        sub_num = res_tbl.select(flat_cols)[due_row_idxs]
        if all(
            sub_num[c].dtype == pl.Float64 and sub_num[c].null_count() == 0
            for c in flat_cols
        ):
            big_mat = sub_num.to_numpy()
        else:
            big_mat = sub_num.select(
                pl.col(flat_cols).cast(pl.Float64).fill_null(0.0)
            ).to_numpy()
        return [big_mat[:, i * size : (i + 1) * size] for i in range(4)]
    due_slice = res_tbl[due_row_idxs]
    groups: list[np.ndarray] = []
    for cols_s in suffix_cols:
        arr = np.zeros((len(due_row_idxs), size), dtype=np.float64)
        for idx, col in enumerate(cols_s):
            if col in fields:
                arr[:, idx] = due_slice[col].cast(pl.Float64).fill_null(0.0).to_numpy()
        groups.append(arr)
    return groups


def _extract_resource_factors(
    state: GameState, elapsed_map: Mapping[int, float]
) -> tuple[dict[int, float], dict[int, float]]:
    from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
    from sp2.systems.sp2_political_factors import find_resource_factor

    res_factor_by_cid: dict[int, float] = {}
    priv_frac_by_cid: dict[int, float] = {}
    res_tbl = state.tables.get("sp2_country_resources")
    if res_tbl is None or res_tbl.is_empty() or "id" not in res_tbl.columns:
        return res_factor_by_cid, priv_frac_by_cid
    fields = set(res_tbl.columns)
    has_all_p = all(f"{p}_export_desired" in fields for p in SP2_RESOURCE_PREFIXES)
    has_all_d = all(f"{p}_import_desired" in fields for p in SP2_RESOURCE_PREFIXES)
    if not (has_all_p and has_all_d):
        return res_factor_by_cid, priv_frac_by_cid

    all_ids = cast(list[int], res_tbl["id"].cast(pl.Int64).to_list())
    due_ids_set = set(elapsed_map)
    due_row_idxs = [i for i, cid in enumerate(all_ids) if cid in due_ids_set]
    if not due_row_idxs:
        return res_factor_by_cid, priv_frac_by_cid

    size = len(SP2_RESOURCE_PREFIXES)
    suffix_cols = [
        [f"{p}_{suffix}" for p in SP2_RESOURCE_PREFIXES]
        for suffix in ("export_desired", "import", "export", "import_desired")
    ]
    groups = _slice_resource_groups(res_tbl, fields, due_row_idxs, suffix_cols, size)

    priv_list: list[float] | None = None
    if all(f"{p}_gvt_ctrl" in fields for p in SP2_RESOURCE_PREFIXES):
        g_cols = [f"{p}_gvt_ctrl" for p in SP2_RESOURCE_PREFIXES]
        g_sub = res_tbl.select(g_cols)[due_row_idxs]
        if all(
            g_sub[c].dtype == pl.Boolean and g_sub[c].null_count() == 0 for c in g_cols
        ):
            g_mat = g_sub.to_numpy()
        else:
            g_mat = g_sub.select(
                pl.col(g_cols).cast(pl.Boolean).fill_null(False)
            ).to_numpy()
        priv_list = cast(list[float], ((~g_mat).sum(axis=1) / 27.0).tolist())

    due_cids = [all_ids[i] for i in due_row_idxs]
    g0 = cast(list[list[float]], groups[0].tolist())
    g1 = cast(list[list[float]], groups[1].tolist())
    g2 = cast(list[list[float]], groups[2].tolist())
    g3 = cast(list[list[float]], groups[3].tolist())
    for row_i, rcid in enumerate(due_cids):
        res_factor_by_cid[rcid] = find_resource_factor(
            g0[row_i], g1[row_i], g2[row_i], g3[row_i]
        )
        if priv_list is not None:
            priv_frac_by_cid[rcid] = priv_list[row_i]
    return res_factor_by_cid, priv_frac_by_cid


_POL_FLOAT_SPECS: dict[str, float] = {
    "pop_15_65_unemployed": 0.0,
    "economic_health": 0.5,
    "human_development": 0.5,
    "gvt_stability": 0.5,
    "budget_expense_ratio_healthcare": 0.5,
    "budget_expense_ratio_education": 0.5,
    "budget_expense_ratio_telecom": 0.5,
    "human_development_bonus": 0.0,
    "gdp_value_base": 0.0,
    "country_economic_model": 0.0,
    "pop_in_poverty": 0.0,
    "corruption_level_expected": 0.0,
    "budget_expense_ratio_government": 0.5,
    "budget_revenue_imf": 0.0,
    "gdp_value": 0.0,
    "personal_income_tax": 0.0,
    "budget_expense_ratio_environ": 0.5,
    "budget_expense_ratio_infra": 0.5,
    "gvt_stability_expected": 0.5,
    "max_religion_pct": 1.0,
    "max_language_pct": 1.0,
    "gvt_approval_expected": 0.5,
    "area_total": 1.0,
    "country_political_ideology": 0.0,
    "pop_political_ideology": 0.0,
    "budget_expense_ratio_propaganda": 0.5,
    "ai_individualism": 0.5,
    "ai_hierarchical_distance": 0.5,
    "ai_male_female": 0.5,
}
_POL_INT_SPECS: dict[str, int] = {
    "pop_15_65": 1,
    "pop_political_control": 1,
    "gvt_type": GVT_MULTI_PARTY_DEMOCRACY,
    "population": 1,
}


class _CountryColumnCache:
    """Single-pass batched column cache for CountryIterate political sub-passes."""

    def __init__(self, countries: pl.DataFrame) -> None:
        self.countries = countries
        self.cols = set(countries.columns)
        self.height = countries.height
        batch_exprs: list[pl.Expr] = []
        self._direct: set[str] = set()
        for name, default in _POL_FLOAT_SPECS.items():
            if name in self.cols:
                s = countries[name]
                if s.dtype == pl.Float64 and s.null_count() == 0:
                    self._direct.add(name)
                else:
                    batch_exprs.append(
                        pl.col(name).cast(pl.Float64).fill_null(default).alias(name)
                    )
        for name, default in _POL_INT_SPECS.items():
            if name in self.cols:
                s = countries[name]
                if s.dtype == pl.Int64 and s.null_count() == 0:
                    self._direct.add(name)
                else:
                    batch_exprs.append(
                        pl.col(name).cast(pl.Int64).fill_null(default).alias(name)
                    )
        self._batched = countries.select(batch_exprs) if batch_exprs else None
        self._batched_cols = (
            set(self._batched.columns) if self._batched is not None else set()
        )
        self.f_cache: dict[str, list[float]] = {}
        self.i_cache: dict[str, list[int]] = {}
        self.b_cache: dict[str, list[bool]] = {}

    def get_f(self, name: str, default: float) -> list[float]:
        if name not in self.f_cache:
            if name in self._direct:
                self.f_cache[name] = cast(list[float], self.countries[name].to_list())
            elif self._batched is not None and name in self._batched_cols:
                self.f_cache[name] = cast(list[float], self._batched[name].to_list())
            else:
                self.f_cache[name] = [default] * self.height
        return self.f_cache[name]

    def get_i(self, name: str, default: int) -> list[int]:
        if name not in self.i_cache:
            if name in self._direct:
                self.i_cache[name] = cast(list[int], self.countries[name].to_list())
            elif self._batched is not None and name in self._batched_cols:
                self.i_cache[name] = cast(list[int], self._batched[name].to_list())
            else:
                self.i_cache[name] = [default] * self.height
        return self.i_cache[name]

    def get_b(self, name: str, default: bool) -> list[bool]:
        if name not in self.b_cache:
            self.b_cache[name] = _bool_list(self.countries, name, default)
        return self.b_cache[name]


def _pass_unemployment_and_hdi(
    cache: _CountryColumnCache,
    cids: list[int],
    due_indices: list[int],
    elapsed_map: Mapping[int, float],
    res_factor_by_cid: Mapping[int, float],
    pending: list[pl.Series | pl.Expr],
) -> bool:
    from sp2.systems.sp2_political_factors import (
        compute_human_development,
        compute_unemployment,
    )

    cols = cache.cols
    if {"pop_15_65_unemployed", "economic_health"}.issubset(cols):
        new_u = list(cache.get_f("pop_15_65_unemployed", 0.0))
        eh_list = cache.get_f("economic_health", 0.5)
        for i in due_indices:
            new_u[i] = compute_unemployment(eh_list[i])
        cache.f_cache["pop_15_65_unemployed"] = new_u
        pending.append(pl.Series("pop_15_65_unemployed", new_u, dtype=pl.Float64))

    hdi_req = {
        "human_development",
        "gvt_stability",
        "budget_expense_ratio_healthcare",
        "budget_expense_ratio_education",
        "budget_expense_ratio_telecom",
    }
    if not (hdi_req.issubset(cols) and res_factor_by_cid):
        return False
    new_hdi = list(cache.get_f("human_development", 0.5))
    stab_l = cache.get_f("gvt_stability", 0.5)
    hc_l = cache.get_f("budget_expense_ratio_healthcare", 0.5)
    edu_l = cache.get_f("budget_expense_ratio_education", 0.5)
    tel_l = cache.get_f("budget_expense_ratio_telecom", 0.5)
    cl_l = cache.get_b("child_labor", False)
    hdb_l = cache.get_f("human_development_bonus", 0.0)
    for i in due_indices:
        cid = cids[i]
        if cid in res_factor_by_cid:
            new_hdi[i] = compute_human_development(
                new_hdi[i],
                hc_l[i],
                edu_l[i],
                tel_l[i],
                res_factor_by_cid[cid],
                stab_l[i],
                cl_l[i],
                hdb_l[i],
                elapsed_map[cid] / DAYS_PER_YEAR,
            )
    cache.f_cache["human_development"] = new_hdi
    pending.append(pl.Series("human_development", new_hdi, dtype=pl.Float64))
    return True


def _pass_poverty_and_corruption(
    cache: _CountryColumnCache,
    cids: list[int],
    act: list[bool],
    due_indices: list[int],
    elapsed_map: Mapping[int, float],
    priv_frac_by_cid: Mapping[int, float],
    pending: list[pl.Series | pl.Expr],
) -> None:
    cols = cache.cols
    if {
        "pop_in_poverty",
        "economic_health",
        "country_economic_model",
        "gdp_value_base",
        "pop_15_65",
    }.issubset(cols):
        gdp_b = cache.get_f("gdp_value_base", 0.0)
        p1565 = cache.get_i("pop_15_65", 1)
        ehealth = cache.get_f("economic_health", 0.5)
        econ_mod = cache.get_f("country_economic_model", 0.0)
        new_pov = list(cache.get_f("pop_in_poverty", 0.0))
        active_ratios = [
            gdp_b[i] / max(1, p1565[i]) for i in range(cache.height) if act[i]
        ]
        avg_gdp_pc = (sum(active_ratios) / len(active_ratios)) if active_ratios else 0.0
        for i in due_indices:
            cid = cids[i]
            freq = elapsed_map[cid] / DAYS_PER_YEAR
            avg_econ = 0.0 if (gdp_b[i] / max(1, p1565[i])) > avg_gdp_pc else 1.0
            c_em = econ_mod[i] if econ_mod[i] > 0.0 else priv_frac_by_cid.get(cid, 0.5)
            res = ((((1.0 - ehealth[i]) * c_em) * 2.0) - 1.0) * 0.7 + (avg_econ * 0.3)
            mult = 1.0 + (((res * 2.0) - 1.0) / 100.0)
            new_pov[i] = max(
                0.0, min(0.9, new_pov[i] + ((new_pov[i] * mult) - new_pov[i]) * freq)
            )
        cache.f_cache["pop_in_poverty"] = new_pov
        pending.append(pl.Series("pop_in_poverty", new_pov, dtype=pl.Float64))

    corr_req = {
        "corruption_level_expected",
        "budget_expense_ratio_government",
        "human_development",
        "budget_revenue_imf",
        "gdp_value",
        "personal_income_tax",
        "budget_expense_ratio_education",
        "budget_expense_ratio_environ",
        "budget_expense_ratio_healthcare",
        "budget_expense_ratio_telecom",
        "budget_expense_ratio_infra",
    }
    if corr_req.issubset(cols):
        new_ce = list(cache.get_f("corruption_level_expected", 0.0))
        gov_r, hdi_l = (
            cache.get_f("budget_expense_ratio_government", 0.5),
            cache.get_f("human_development", 0.5),
        )
        imf_l, gdp_l = (
            cache.get_f("budget_revenue_imf", 0.0),
            cache.get_f("gdp_value", 0.0),
        )
        pit_l, edu_l = (
            cache.get_f("personal_income_tax", 0.0),
            cache.get_f("budget_expense_ratio_education", 0.5),
        )
        env_l, hc_l = (
            cache.get_f("budget_expense_ratio_environ", 0.5),
            cache.get_f("budget_expense_ratio_healthcare", 0.5),
        )
        tel_l, inf_l = (
            cache.get_f("budget_expense_ratio_telecom", 0.5),
            cache.get_f("budget_expense_ratio_infra", 0.5),
        )
        for i in due_indices:
            new_ce[i] = compute_corruption_expected(
                gov_r[i],
                hdi_l[i],
                imf_l[i],
                gdp_l[i],
                pit_l[i],
                edu_l[i],
                env_l[i],
                hc_l[i],
                tel_l[i],
                inf_l[i],
            )
        pending.append(pl.Series("corruption_level_expected", new_ce, dtype=pl.Float64))


def _pass_stability_and_approval(
    cache: _CountryColumnCache,
    cids: list[int],
    due_indices: list[int],
    res_factor_by_cid: Mapping[int, float],
    pending: list[pl.Series | pl.Expr],
) -> None:
    from sp2.systems.sp2_political_factors import (
        compute_gvt_approval_expected,
        compute_gvt_stability_expected,
    )

    cols = cache.cols
    stab_req = {
        "gvt_stability_expected",
        "human_development",
        "gdp_value",
        "pop_political_control",
        "max_religion_pct",
        "max_language_pct",
        "gvt_type",
        "martial_law",
        "personal_income_tax",
    }
    if stab_req.issubset(cols) and res_factor_by_cid:
        new_se = list(cache.get_f("gvt_stability_expected", 0.5))
        hdi_l, gdp_l = (
            cache.get_f("human_development", 0.5),
            cache.get_f("gdp_value", 0.0),
        )
        ppol_l = cache.get_i("pop_political_control", 1)
        rel_l, lang_l = (
            cache.get_f("max_religion_pct", 1.0),
            cache.get_f("max_language_pct", 1.0),
        )
        gt_l = cache.get_i("gvt_type", GVT_MULTI_PARTY_DEMOCRACY)
        ml_l, pit_l, war_l = (
            cache.get_b("martial_law", False),
            cache.get_f("personal_income_tax", 0.0),
            cache.get_b("is_at_war", False),
        )
        for i in due_indices:
            cid = cids[i]
            if cid in res_factor_by_cid:
                new_se[i] = compute_gvt_stability_expected(
                    res_factor_by_cid[cid],
                    hdi_l[i],
                    gdp_l[i],
                    ppol_l[i],
                    rel_l[i],
                    lang_l[i],
                    gt_l[i],
                    war_l[i],
                    ml_l[i],
                    pit_l[i],
                )
        pending.append(pl.Series("gvt_stability_expected", new_se, dtype=pl.Float64))

    appr_req = {
        "gvt_approval_expected",
        "personal_income_tax",
        "pop_15_65_unemployed",
        "gvt_stability",
        "human_development",
        "population",
        "area_total",
        "country_political_ideology",
        "pop_political_ideology",
        "freedom_of_speech",
        "freedom_of_demonstration",
        "martial_law",
        "budget_expense_ratio_telecom",
        "budget_expense_ratio_infra",
        "budget_expense_ratio_environ",
        "budget_expense_ratio_healthcare",
        "budget_expense_ratio_education",
        "budget_expense_ratio_propaganda",
        "ai_individualism",
        "ai_hierarchical_distance",
        "ai_male_female",
    }
    if appr_req.issubset(cols):
        new_ae = list(cache.get_f("gvt_approval_expected", 0.5))
        pit_l, u_l = (
            cache.get_f("personal_income_tax", 0.0),
            cache.get_f("pop_15_65_unemployed", 0.0),
        )
        st_l, hdi_l = (
            cache.get_f("gvt_stability", 0.5),
            cache.get_f("human_development", 0.5),
        )
        pop_l, area_l = cache.get_i("population", 1), cache.get_f("area_total", 1.0)
        cideo_l, pideo_l = (
            cache.get_f("country_political_ideology", 0.0),
            cache.get_f("pop_political_ideology", 0.0),
        )
        sp_l, dm_l, ml_l = (
            cache.get_b("freedom_of_speech", True),
            cache.get_b("freedom_of_demonstration", True),
            cache.get_b("martial_law", False),
        )
        tel_l, inf_l = (
            cache.get_f("budget_expense_ratio_telecom", 0.5),
            cache.get_f("budget_expense_ratio_infra", 0.5),
        )
        env_l, hc_l = (
            cache.get_f("budget_expense_ratio_environ", 0.5),
            cache.get_f("budget_expense_ratio_healthcare", 0.5),
        )
        edu_l, prp_l = (
            cache.get_f("budget_expense_ratio_education", 0.5),
            cache.get_f("budget_expense_ratio_propaganda", 0.5),
        )
        ind_l, hie_l, mf_l = (
            cache.get_f("ai_individualism", 0.5),
            cache.get_f("ai_hierarchical_distance", 0.5),
            cache.get_f("ai_male_female", 0.5),
        )
        for i in due_indices:
            new_ae[i] = compute_gvt_approval_expected(
                pit_l[i],
                u_l[i],
                st_l[i],
                hdi_l[i],
                pop_l[i],
                area_l[i],
                cideo_l[i],
                pideo_l[i],
                sp_l[i],
                dm_l[i],
                ml_l[i],
                tel_l[i],
                inf_l[i],
                env_l[i],
                hc_l[i],
                edu_l[i],
                prp_l[i],
                ind_l[i],
                hie_l[i],
                mf_l[i],
            )
        pending.append(pl.Series("gvt_approval_expected", new_ae, dtype=pl.Float64))


def _pass_inflation_and_health(
    countries: pl.DataFrame,
    cache: _CountryColumnCache,
    cids: list[int],
    due_indices: list[int],
    pending: list[pl.Series | pl.Expr],
) -> None:
    cols = cache.cols
    if {"economic_health", "inflation_expected"}.issubset(cols):
        due_cids = [cids[i] for i in due_indices]
        old_health = pl.col("economic_health")
        target = (
            pl.when(old_health > 0.5)
            .then(0.16 * old_health - 0.06)
            .otherwise(0.04 * old_health)
        )
        pending.append(
            pl.when(pl.col("id").is_in(due_cids) & old_health.is_not_null())
            .then(target.cast(pl.Float32))
            .otherwise(pl.col("inflation_expected"))
            .cast(countries.schema["inflation_expected"])
            .alias("inflation_expected")
        )
    if {
        "economic_health",
        "infrastructure",
        "human_development",
        "interest_level",
    }.issubset(cols):
        infra_raw = cast(list[float | None], countries["infrastructure"].to_list())
        hdi_raw: Sequence[float | None] = (
            cache.f_cache["human_development"]
            if "human_development" in cache.f_cache
            else cast(list[float | None], countries["human_development"].to_list())
        )
        int_raw = cast(list[float | None], countries["interest_level"].to_list())
        health: list[float | None] = [None] * countries.height
        for i in due_indices:
            v_inf, v_hdi, v_int = infra_raw[i], hdi_raw[i], int_raw[i]
            if (
                v_inf is not None
                and v_hdi is not None
                and v_int is not None
                and isfinite(v_inf)
                and isfinite(v_hdi)
                and isfinite(v_int)
            ):
                health[i] = economic_health(v_inf, v_hdi, v_int)
        updated = pl.Series("economic_health", health, dtype=pl.Float32)
        pending.append(
            pl.coalesce(pl.lit(updated), "economic_health")
            .cast(countries.schema["economic_health"])
            .alias("economic_health")
        )


def _apply_country_political_passes(
    state: GameState, countries: pl.DataFrame, elapsed_map: Mapping[int, float]
) -> pl.DataFrame:
    """Execute CountryIterate political passes (2a-2h) with single-pass column extraction and one batched write."""
    cids = cast(list[int], countries["id"].cast(pl.Int64).to_list())
    act = _bool_list(countries, "activated", True)
    due_indices = [
        i for i, cid in enumerate(cids) if act[i] and elapsed_map.get(cid, 0.0) > 0.0
    ]
    res_factor_by_cid, priv_frac_by_cid = _extract_resource_factors(state, elapsed_map)
    cache = _CountryColumnCache(countries)
    pending: list[pl.Series | pl.Expr] = []
    need_tax_refresh = _pass_unemployment_and_hdi(
        cache, cids, due_indices, elapsed_map, res_factor_by_cid, pending
    )
    _pass_poverty_and_corruption(
        cache, cids, act, due_indices, elapsed_map, priv_frac_by_cid, pending
    )
    _pass_stability_and_approval(cache, cids, due_indices, res_factor_by_cid, pending)
    _pass_inflation_and_health(countries, cache, cids, due_indices, pending)
    if pending:
        countries = countries.with_columns(pending)
    if need_tax_refresh:
        # CountryIterate reprices tax after updating human development
        # (sp2_world_behavior.cpp:1708–1725).
        countries = refresh_income_tax(countries, pl.col("id").is_in(list(elapsed_map)))
    return countries


def _election_result(
    country: dict[str, Any], parties: list[dict[str, Any]]
) -> tuple[int, dict[int, float]] | None:
    from sp2.systems.sp2_political_factors import (
        SP2PartyRecord,
        tally_democratic_election,
    )

    # Imported saves can retain a separate incumbent for each historical regime.
    leader = country.get("leader_party_id")
    if leader is None or [p["party_id"] for p in parties if p["in_power"]] != [leader]:
        return None
    if len({p["party_id"] for p in parties}) != len(parties):
        return None
    inputs = (
        country.get("gvt_approval"),
        country.get("budget_expense_ratio_government"),
        country.get("pop_political_ideology"),
    )
    if any(value is None or not isfinite(value) for value in inputs):
        return None
    records = [
        SP2PartyRecord(
            party_id=p["party_id"],
            gvt_type=p["gvt_type"],
            status=p["status"],
            political_ideology=p["political_ideology"],
            percentage=p["percentage"],
        )
        for p in parties
    ]
    return tally_democratic_election(records, leader, *inputs)


def _apply_election_party_shares(
    candidates: list[dict[str, object]],
    winner: int,
    shares: Mapping[int, float],
    updated: dict[str, list[object]],
    index: int,
) -> None:
    for party in candidates:
        pid = cast(int, party["party_id"])
        party["percentage"] = shares[pid]
        party["in_power"] = pid == winner
        if party["in_power"] and "country_political_ideology" in updated:
            updated["country_political_ideology"][index] = party["political_ideology"]


def _run_elections(state: GameState, countries: pl.DataFrame, day: float) -> None:
    parties = state.tables.get("sp2_parties")
    if (
        day <= 0
        or parties is None
        or parties.is_empty()
        or "next_election_day" not in countries
    ):
        return
    due = countries.select(
        "id",
        "gvt_type",
        "next_election_day",
        pl.col("activated")
        if "activated" in countries
        else pl.lit(True).alias("activated"),
    ).filter(
        pl.col("activated")
        & pl.col("gvt_type").is_in(
            [GVT_SINGLE_PARTY_DEMOCRACY, GVT_MULTI_PARTY_DEMOCRACY]
        )
        & pl.col("next_election_day").is_between(0.0, day)
    )
    if due.is_empty():
        return

    party_rows = parties.to_dicts()
    by_country: dict[int, list[dict[str, Any]]] = {}
    for party in party_rows:
        if party["gvt_type"] == GVT_MULTI_PARTY_DEMOCRACY:
            by_country.setdefault(party["country_id"], []).append(party)

    # SDK IterateForElections schedules from execution time. Synthetic worlds
    # without packed calendar fields use the original 365-day simulation year.
    following = (
        next_election_day(day, GAME_EPOCH.year)
        if "next_election" in countries
        else day + 4 * DAYS_PER_YEAR
    )
    updated = {
        key: countries[key].to_list()
        for key in (
            "next_election_day",
            "leader_party_id",
            "country_political_ideology",
        )
        if key in countries
    }
    indices = {cid: i for i, cid in enumerate(countries["id"])}
    results = []
    for cid in due["id"]:
        index = indices[cid]
        country = countries.row(index, named=True)
        candidates = by_country.get(cid, [])
        updated["next_election_day"][index] = following
        outcome = _election_result(country, candidates)
        if outcome is None:
            continue
        winner, shares = outcome
        # SDK sp2_world_behavior.cpp:4409–4419 publishes the winner even
        # when the incumbent stays. Freeze the location before a later relocation.
        name_id = next(p.get("name_id") for p in candidates if p["party_id"] == winner)
        point = capital_position(state.tables, country.get("capital_id"))
        results.append(
            (
                cid,
                day,
                country["next_election_day"],
                country["leader_party_id"],
                winner,
                name_id,
                *(point or (None, None)),
            )
        )
        updated["leader_party_id"][index] = winner
        _apply_election_party_shares(candidates, winner, shares, updated, index)

    state.update_table(
        "sp2_countries",
        countries.with_columns(
            pl.Series(key, values, dtype=countries.schema[key])
            for key, values in updated.items()
        ),
    )
    if not results:
        return
    records = pl.DataFrame(
        results,
        orient="row",
        schema={
            "country_id": pl.Int64,
            "simulation_day": pl.Float64,
            "scheduled_day": pl.Float64,
            "previous_leader": pl.Int64,
            "resulting_leader": pl.Int64,
            "winner_name_id": pl.Int64,
            "capital_longitude": pl.Float64,
            "capital_latitude": pl.Float64,
        },
    )
    history = state.tables.get("sp2_election_history")
    if history is not None:
        # Earlier histories have no historical coordinates or name keys.
        records = pl.concat([history, records], how="diagonal")
    state.update_table("sp2_parties", pl.DataFrame(party_rows, schema=parties.schema))
    state.update_table(
        "sp2_election_history",
        records.group_by("country_id", maintain_order=True).tail(8),
    )
