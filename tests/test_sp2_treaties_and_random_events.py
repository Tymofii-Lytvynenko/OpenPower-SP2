"""Regression tests for SP2 runtime treaties, Economic Partnership bonuses, and random events."""

from __future__ import annotations

from ctypes import c_float
from math import inf, nextafter
from pathlib import Path

import polars as pl
import pytest
from sp2.systems.sp2_country_economy_system import SP2CountryEconomySystem
from sp2.systems.sp2_demographics_system import SP2DemographicsSystem
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.sp2_random_events import (
    ECONOMIC_EVENT_CATALOG,
    SeededRandomSource,
    SP2ControlledEventTrigger,
    apply_economic_random_event,
    daily_economic_event_rates,
    run_with_controlled_event_replay,
    select_economic_event,
    select_weighted_economic_event,
)
from sp2.systems.sp2_treaty_bonuses import compute_economic_partnership_bonuses
from src.shared.state import GameState


class _StubRng:
    def __init__(self, values: list[float]) -> None:
        self._values = list(values)
        self._idx = 0

    def uniform_unit(self) -> float:
        val = self._values[self._idx % len(self._values)]
        self._idx += 1
        return val

    def export_state(self) -> dict[str, object]:
        return {"idx": self._idx}

    def import_state(self, data: dict[str, object]) -> None:
        self._idx = int(data.get("idx", 0))


def test_economic_partnership_filters_inactive_non_ep_and_suspended_members() -> None:
    prod = {
        1: [1000.0] * 27,
        2: [100.0] * 27,
        3: [100.0] * 27,
    }
    treaties = [
        # Active EconomicPartnership (type 6): only active members 1 & 2 (country 3 suspended/absent)
        (6, True, [1, 2]),
        # Inactive EconomicPartnership: must NOT contribute
        (6, False, [1, 3]),
        # Active CommonMarket (type 7): must NOT contribute to EP bonus
        (7, True, [1, 3]),
    ]
    bonuses = compute_economic_partnership_bonuses(treaties, prod)
    # Country 1 is the max producer (ratio == 1.0) -> 0.0 bonus.
    assert bonuses[1][0] == pytest.approx(0.0)
    # Country 2 has ratio = (1000+1)/(100+1) = 9.910891 < 10.0 -> 0.001 * ratio / 10.0
    expected_c2 = 0.001 * ((1001.0 / 101.0) / 10.0)
    assert bonuses[2][0] == pytest.approx(expected_c2)
    # Country 3 was only in inactive EP and CommonMarket -> strictly 0.0.
    assert bonuses[3][0] == pytest.approx(0.0)


def test_seeded_rng_checkpoint_roundtrip_and_event_selection() -> None:
    rng_a = SeededRandomSource(seed=42)
    _ = rng_a.uniform_unit()
    saved = rng_a.export_state()

    rng_b = SeededRandomSource(seed=999)
    rng_b.import_state(saved)
    assert [rng_a.uniform_unit() for _ in range(5)] == [rng_b.uniform_unit() for _ in range(5)]

    # SDK threshold: (prob / 30.0) * region_pct * days_spent = (0.3 / 30.0) * 0.5 * 10.0 = 0.05.
    probs = {"stock_market_crash": 0.3, "economic_boom": 0.3}
    assert select_economic_event(probs, 0.5, 10.0, _StubRng([0.049])) == "stock_market_crash"
    assert select_economic_event(probs, 0.5, 10.0, _StubRng([0.051, 0.051])) is None


@pytest.mark.parametrize("share,days,prob", [(0.4, 2.3, 0.07), (0.123, 18.5, 0.8), (1.0, 0.09, 0.3)])
def test_economic_event_threshold_and_draw_order(share, days, prob):
    def f32(value):
        return c_float(value).value

    weight = f32(f32(f32(prob) / 30.0) * f32(share))
    threshold = f32(weight * f32(days))
    probabilities = {
        "economic_boom": prob,
        "economic_depression": 0.0,
        "stock_market_crash": prob,
    }
    ordered = ((key, probabilities[key]) for key in ECONOMIC_EVENT_CATALOG if key in probabilities)
    rates = tuple(daily_economic_event_rates(ordered))
    below = nextafter(threshold, -inf)
    for rolls, expected, count in (
        ([below], "stock_market_crash", 1),
        ([threshold, below], "economic_boom", 2),
        ([threshold, threshold], None, 2),
    ):
        mapped, weighted = _StubRng(rolls), _StubRng(rolls)
        assert select_economic_event(probabilities, share, days, mapped) == expected
        assert select_weighted_economic_event(rates, share, days, weighted) == expected
        assert mapped.export_state() == weighted.export_state() == {"idx": count}


def test_positive_probability_rounded_to_zero_still_consumes_a_draw():
    probabilities = {"stock_market_crash": 1e-50, "economic_depression": 1.0}
    rng = _StubRng([0.0, 0.99])
    assert select_economic_event(probabilities, 1.0, 30.0, rng) == "economic_depression"
    assert rng.export_state() == {"idx": 2}


def test_economic_random_event_effects_and_controlled_replay_ordering() -> None:
    assert ECONOMIC_EVENT_CATALOG["stock_market_crash"].target_resource_pct == pytest.approx(-0.02)
    assert ECONOMIC_EVENT_CATALOG["stock_market_crash"].friend_resource_pct == pytest.approx(-0.01)

    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "last_iteration": [0.0, 0.0, 0.0],
                    "available_money": [1000.0, 1000.0, 1000.0],
                    "budget_revenue_tax": [700.0] * 3,
                    "budget_revenue_tourism": [200.0] * 3,
                    "budget_revenue_exports": [50.0] * 3,
                    "budget_revenue_imf": [50.0] * 3,
                    "gvt_approval": [0.5, 0.5, 0.5],
                    "economic_health": [0.5, 0.5, 0.5],
                    "global_tax_mod": [0.0, 0.0, 0.0],
                    "budget_expense_ratio_environ": [0.5, 0.5, 0.5],
                    "budget_expense_ratio_education": [0.5, 0.5, 0.5],
                }
            ),
            "sp2_country_resources": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "cereals_export_desired": [1000.0, 1000.0, 1000.0],
                    "cereals_import_desired": [5000.0, 5000.0, 5000.0],
                }
            ),
        }
    )
    apply_economic_random_event(state, "economic_depression", target_country_id=2, friend_country_ids=[3])
    r = state.tables["sp2_country_resources"]
    c = state.tables["sp2_countries"]
    assert float(r["cereals_export_desired"][0]) == pytest.approx(1000.0)
    assert float(r["cereals_export_desired"][1]) == pytest.approx(960.0)  # -4%
    assert float(r["cereals_export_desired"][2]) == pytest.approx(990.0)  # -1%
    assert float(c["available_money"][1]) == pytest.approx(990.0)  # -1% wealth
    assert float(c["available_money"][2]) == pytest.approx(995.0)  # -0.5% wealth
    assert float(c["gvt_approval"][1]) == pytest.approx(0.4)  # -0.10 approval

    # Controlled replay: country 1 iterates BEFORE crash on country 2; country 2 & 3 iterate AFTER.
    state2 = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "last_iteration": [0.0, 0.0],
                    "economic_health": [0.5, 0.5],
                    "global_tax_mod": [0.0, 0.0],
                    "budget_expense_ratio_environ": [0.5, 0.5],
                }
            ),
            "sp2_country_resources": pl.DataFrame(
                {
                    "id": [1, 2],
                    "cereals_export_desired": [1000.0, 1000.0],
                    "cereals_import_desired": [5000.0, 5000.0],
                }
            ),
        }
    )
    trig = SP2ControlledEventTrigger(
        trigger_before_country_id=2,
        event_id="stock_market_crash",
        target_country_id=2,
        friend_country_ids=(),
    )
    run_with_controlled_event_replay(
        state2,
        [(1, 365.0), (2, 365.0)],
        [trig],
        SP2DemographicsSystem(),
        SP2CountryEconomySystem(),
    )
    r2 = state2.tables["sp2_country_resources"]
    # Country 1 grew +0.75% without crash (1007.5); country 2 crashed -2% (980.0) then grew +0.75% (987.35).
    assert float(r2["cereals_export_desired"][0]) == pytest.approx(1007.5)
    assert float(r2["cereals_export_desired"][1]) == pytest.approx(980.0 * 1.0075)


def test_real_save_treaty_deserialization_and_partnership_production_fidelity() -> None:
    save_dir = Path(r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\save")
    d0 = save_dir / "usa_day0.gss"
    d15 = save_dir / "usa_day15.gss"
    if not (d0.is_file() and d15.is_file()):
        pytest.skip("Local SP2 reference saves unavailable")

    from sp2_importer.country_save_decoder import (
        countries_to_polars,
        country_resources_to_polars,
        market_resources_to_polars,
        parse_countries,
    )
    from sp2_importer.save_importer import (
        parse_cities,
        parse_regions,
        parse_server_save_block,
        parse_unit_designs,
        parse_unit_groups,
        regions_to_polars,
    )
    from sp2_importer.treaty_save_decoder import (
        parse_treaty_section,
        treaties_to_polars,
    )

    def _load(p: Path):
        raw = p.read_bytes()
        h = parse_server_save_block(raw)
        _, end, grp_count = parse_unit_designs(raw, 181, h.dal_unit_design_count)
        ug = parse_unit_groups(raw, end + 4, grp_count)
        _, c_end, nb_reg = parse_cities(raw, ug.end_offset + 4, ug.next_city_count)
        regs, r_end, nb_c = parse_regions(raw, c_end + 4, nb_reg)
        ctrs, c_end_off = parse_countries(raw, r_end + 4, nb_c)
        tsec = parse_treaty_section(raw, c_end_off, nb_c)
        return regs, ctrs, tsec

    r0, c0, tsec0 = _load(d0)
    _, c15, tsec15 = _load(d15)
    assert len(tsec0.treaties) == 114
    assert len(tsec15.treaties) == 114
    assert sum(1 for t in tsec0.treaties if t.treaty_type == 6 and t.is_active) == 40

    iterated = [(a.country_id, b.last_iteration) for a, b in zip(c0, c15) if b.last_iteration > a.last_iteration + 1e-9]
    resources = market_resources_to_polars(c0, SP2_RESOURCE_PREFIXES)
    assert resources.height == len(c0)
    assert resources["meat_taxes"].to_list() == [c.resources[2][6] if c.activated else 0.0 for c in c0]

    state = GameState(
        tables={
            "sp2_countries": countries_to_polars(c0),
            "sp2_territories": regions_to_polars(r0).filter(pl.col("id") > 0),
            "sp2_country_resources": resources,
            "sp2_treaties": treaties_to_polars(tsec0),
        }
    )
    state.globals["sp2_scheduled_countries"] = iterated
    SP2DemographicsSystem().update(state, 1.0)
    SP2CountryEconomySystem().update(state, 1.0)

    res0 = country_resources_to_polars(c0)
    res15 = country_resources_to_polars(c15)
    sim_prods = [
        float(row[f"{pfx}_export_desired"])
        for row in state.tables["sp2_country_resources"].iter_rows(named=True)
        for pfx in SP2_RESOURCE_PREFIXES
    ]
    df = pl.DataFrame(
        {
            "cid": res0["country_id"],
            "p0": res0["production"],
            "p15": res15["production"],
            "psim": sim_prods,
        }
    ).filter((pl.col("cid") >= 5) & (pl.col("cid") <= 138))
    ref_sum = float((df["p15"] - df["p0"]).sum())
    sim_sum = float((df["psim"] - df["p0"]).sum())
    assert abs(sim_sum - ref_sum) / abs(ref_sum) < 0.0005  # < 0.05% across 134 pre-crash countries!
