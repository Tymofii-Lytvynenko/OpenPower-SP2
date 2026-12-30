"""Investment quotes, ownership, controlled supply and atomic settlement."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.economy_details import ResourcesPanel
from sp2.economy_orders import execute_economy
from sp2.production_increase import ProductionIncreaseAction
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from test_economy_orders import world
from test_economy_windows import scene


def producer(resource="cereals"):
    state = world()
    state.tables["sp2_countries"] = pl.DataFrame(
        {
            "id": [1, 2, 3],
            "activated": [True, True, False],
            "available_money": [-100.0, 29.0, 0.0],
            "production_factor": [0.5, 1.0, 1.0],
        }
    )
    state.tables["sp2_country_resources"] = pl.DataFrame(
        {
            "id": [2, 3, 1],
            resource + "_export_desired": [90.0, 135.0, 100.0],
            resource + "_market_share": [0.4, 0.25, 0.6],
            resource + "_taxes": [0.15, 0.2, 0.1],
            resource + "_gvt_ctrl": [True, False, False],
            resource + "_legal": [True, False, True],
        }
    )
    index = SP2_RESOURCE_PREFIXES.index(resource)
    volumes = [
        [float(j + 1) for j in range(len(SP2_RESOURCE_PREFIXES))] for _ in range(4)
    ]
    for row, amount in zip(volumes, (60.0, 90.0, 140.0, 40.0), strict=True):
        row[index] = amount
    state.tables["sp2_territories"] = pl.DataFrame(
        {
            "id": [14, 11, 13, 12],
            "country_id": [1, 2, 1, 1],
            "military_owner_id": [1, 2, 1, 2],
            "resource_production": volumes,
        }
    )
    return state


@pytest.mark.parametrize("percent", [1, 2, 5, 10, 25])
@pytest.mark.parametrize("resource", ["cereals", "iron_steel", "market_ad"])
def test_investment_changes_only_owned_regions_and_reprices_active_market(
    resource, percent
):
    state = producer(resource)
    before = dict(state.tables)
    order = ProductionIncreaseAction("human", 1, resource, percent, 100.0)
    result = execute_economy(state, order)
    assert result.accepted, result.reason
    tables = state.tables
    for name, table in before.items():
        assert tables[name].schema == table.schema
    assert tables["sp2_countries"]["available_money"].to_list() == [
        -100 - percent,
        29,
        0,
    ]
    index = SP2_RESOURCE_PREFIXES.index(resource)
    expected = before["sp2_territories"]["resource_production"].to_list()
    for i in (0, 2, 3):
        expected[i][index] *= 1 + percent / 100
    assert tables["sp2_territories"]["resource_production"].to_list() == expected
    ledger = tables["sp2_country_resources"]
    assert ledger[resource + "_export_desired"].to_list() == pytest.approx(
        [90, 135, 100 + percent]
    )
    assert ledger[resource + "_market_share"].to_list() == pytest.approx(
        [90 / (191 + percent), 0.25, (100 + percent) / (191 + percent)]
    )
    assert not execute_economy(state, order).accepted
    assert state.tables["sp2_countries"]["available_money"][0] == -100 - percent


@pytest.mark.parametrize(
    "changes",
    [
        {"player_id": "peer"},
        {"actor_country_id": True},
        {"actor_country_id": 2},
        {"resource": "unknown"},
        {"resource": None},
        {"percent": 0},
        {"percent": -1},
        {"percent": True},
        {"percent": 4},
        {"percent": 1.5},
        {"expected_output": float("nan")},
        {"expected_output": float("inf")},
        {"expected_output": -1.0},
        {"expected_output": 100.01},
        {"expected_output": True},
    ],
)
def test_invalid_expansion_preserves_all_tables(changes):
    state = producer()
    before = dict(state.tables)
    order = ProductionIncreaseAction("human", 1, "cereals", 5, 100.0)
    assert not execute_economy(state, replace(order, **changes)).accepted
    assert before.keys() == state.tables.keys()
    for name, table in before.items():
        assert table.equals(state.tables[name]), name


@pytest.mark.parametrize(
    ("name", "expr"),
    [
        ("sp2_countries", pl.lit(False).alias("activated")),
        ("sp2_countries", pl.lit(float("inf")).alias("available_money")),
        ("sp2_countries", pl.lit(0.1).alias("production_factor")),
        ("sp2_territories", pl.lit(2).alias("military_owner_id")),
        ("sp2_territories", pl.col("resource_production").list.slice(0, 26)),
        ("sp2_territories", pl.lit([float("nan")] * 27).alias("resource_production")),
        ("sp2_country_resources", pl.lit(0.0).alias("cereals_export_desired")),
        (
            "sp2_country_resources",
            pl.col("cereals_export_desired").replace(90.0, float("nan")),
        ),
    ],
)
def test_invalid_world_never_charges(name, expr):
    state = producer()
    state.tables[name] = state.tables[name].with_columns(expr)
    before = dict(state.tables)
    revisions = dict(state._table_revisions)
    order = ProductionIncreaseAction("human", 1, "cereals", 5, 100.0)
    assert not execute_economy(state, order).accepted
    assert state._table_revisions == revisions
    for key, table in before.items():
        assert table.equals(state.tables[key]), key


def test_failure_after_regional_writes_restores_every_table(monkeypatch):
    state = producer()
    before = dict(state.tables)
    revisions = dict(state._table_revisions)

    def fail(*args):
        assert state.tables["sp2_territories"] is not before["sp2_territories"]
        raise RuntimeError("posting failed")

    monkeypatch.setattr("sp2.production_increase.adjust_balance", fail)
    with pytest.raises(RuntimeError, match="posting failed"):
        execute_economy(
            state, ProductionIncreaseAction("human", 1, "cereals", 10, 100.0)
        )
    assert state._table_revisions == revisions
    for key, table in before.items():
        assert table.equals(state.tables[key]), key


def test_dialog_requotes_after_a_live_change_and_dispatches_highest_selection_once():
    state = producer()
    key = "resources.increase_production"
    _, frame = scene()
    panel = ResourcesPanel()
    ui = frame.ui
    click = key
    ui.button.side_effect = lambda slot, label, ident, **kw: ident == click
    ui.toggle.side_effect = lambda slot, value, ident, **kw: (ident == click, not value)
    assert panel.render(state, frame)
    assert panel.investment.active
    click = key + ".25"
    assert panel.render(state, frame)
    assert panel.investment.choices == {25}
    ledger = state.tables["sp2_country_resources"]
    state.tables["sp2_country_resources"] = ledger.with_columns(
        pl.lit(110.0).alias("cereals_export_desired")
    )
    click = key + ".apply"
    assert panel.render(state, frame)
    assert not panel.investment.choices
    frame.net_client.send_action.assert_not_called()
    for click in (key + ".10", key + ".2", key + ".apply", key + ".apply"):
        assert panel.render(state, frame)
    frame.net_client.send_action.assert_called_once_with(
        ProductionIncreaseAction("human", 1, "cereals", 10, 110.0)
    )
    state.journal.command_results.append({"command_id": "cmd-1", "status": "executed"})
    assert panel.render(state, frame)
    assert not panel.investment.active
    assert not panel.investment.pending


def test_inspecting_a_foreign_country_cancels_an_unsubmitted_quote():
    state = producer()
    key = "resources.increase_production"
    _, frame = scene(key)
    frame.ui.toggle.return_value = False, False
    panel = ResourcesPanel()
    assert panel.render(state, frame)
    assert panel.investment.active
    foreign = replace(frame, is_own_country=False)
    assert panel.render(state, foreign)
    assert not panel.investment.active
    frame.net_client.send_action.assert_not_called()


@pytest.mark.parametrize("manual", [False, True])
def test_investment_crosses_domestic_demand_before_next_settlement(manual):
    state = producer()
    resources = state.tables["sp2_country_resources"].with_columns(
        pl.Series("cereals_gvt_ctrl", [False, False, manual]),
        pl.lit(False).alias("cereals_meet_consumption"),
        pl.lit(104.0).alias("cereals_import_desired"),
        pl.lit(4.0).alias("cereals_import_order"),
        pl.lit(0.0).alias("cereals_export_order"),
        pl.lit(3.5).alias("cereals_import"),
        pl.lit(4.0).alias("cereals_import_gross"),
    )
    state.tables["sp2_country_resources"] = resources
    order = ProductionIncreaseAction("human", 1, "cereals", 10, 100.0)
    assert execute_economy(state, order).accepted
    ledger = state.tables["sp2_country_resources"]
    assert ledger["id"].equals(resources["id"])
    assert ledger["cereals_import_order"].to_list() == [4, 4, 4 if manual else 0]
    assert ledger["cereals_export_order"].to_list() == pytest.approx([0, 0, 0 if manual else 6])
    assert ledger["cereals_import"].equals(resources["cereals_import"])
    assert ledger["cereals_import_gross"].equals(resources["cereals_import_gross"])
