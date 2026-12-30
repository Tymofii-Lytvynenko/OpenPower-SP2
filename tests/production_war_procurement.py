"""Controlled declarations, autonomous purchases, production and delivery on the installed map."""

from collections import Counter
from pathlib import Path

import polars as pl
import pytest
from bilateral_fixture import existing_wars
from sp2.interactive import start
from sp2.research_orders import research_record
from sp2.systems.sp2_military import (
    SP2MilitaryAction,
    execute_acquisition,
    execute_military_action,
)
from sp2.systems.sp2_production_and_market import production_status
from sp2.systems.sp2_research_and_design import create_custom_unit_design
from sp2.war_procurement import wartime_orders
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from test_session_lifecycle import _config


def _withdraw_fighters(game, player):
    t = game.state.tables
    offers = t["sp2_selling_units"].join(t["sp2_units"], on="unit_id").join(
        t["sp2_unit_designs"].filter(pl.col("unit_type_id") == 8), on="design_id"
    )
    assert offers.height == 56
    for unit, actor in offers.select("unit_id", "owner_id").iter_rows():
        principal = PLAYER if actor == player else f"ai_fiscal_{actor}"
        withdrawal = SP2MilitaryAction(principal, "sell_unit", actor, unit_id=unit)
        assert execute_military_action(game.state, withdrawal).accepted
    assert t["sp2_selling_units"].height == 484


def _same(left, right):
    assert left.time == right.time
    assert left.tables.keys() == right.tables.keys()
    for key, table in left.tables.items():
        assert table.equals(right.tables[key]), key
    assert left.globals == right.globals


def _lot(tables):
    unit = tables["sp2_units"].filter(pl.col("unit_id") == 3511)
    assert unit.select("owner_id", "qty").row(0) == (12, 2)
    return tables["sp2_unit_groups"].filter(pl.col("group_id") == unit["group_id"].item())["status"].item()


@pytest.mark.parametrize("player,buyers,builder,review,locked", [
    (184, (7, 12), 7, 1, False),
    (184, (7, 12), 7, 1, True),
    (183, (77,), 87, 7, False),
])
def test_managed_orders_and_delivery(tmp_path, monkeypatch, player, buyers, builder, review, locked):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, str(player)), services)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    for actor in buyers:
        war = SP2MilitaryAction(f"ai_fiscal_{actor}", "declare_war", actor, target_country_id=player)
        assert not game.execute(war).accepted
        if builder == buyers[0]:
            assert execute_military_action(game.state, war).accepted
    if builder != buyers[0]:
        existing_wars(game.state, player, buyers)
        _withdraw_fighters(game, player)
    if locked:
        # Keep the pre-upgrade control. The type-8 model in stock does
        # not use stealth, so its production bonus stays identical.
        research = game.state.tables["sp2_country_research"]
        game.state.update_table("sp2_country_research", research.with_columns(
            pl.when(pl.col("id") == builder).then(0.0).otherwise(pl.col("max_air_stealth")).alias("max_air_stealth")
        ))
    original = game.state.tables["sp2_units"]
    catalogue = game.state.tables["sp2_unit_designs"]
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(review):
        game.advance(0.6)
    t = game.state.tables
    row = t["sp2_production_queue"].row(0, named=True)
    forecast = production_status(t, builder)[row["request_id"]].days
    print("ORDER", row, forecast, flush=True)
    assert row["builder_country_id"] == builder and row["destination_country_id"] == buyers[0]
    assert row["qty_wanted"] == 25 and row["priority"] == 2 and row["production_speed"] == 0
    if 12 in buyers:
        assert _lot(t) == 4 and t["sp2_selling_units"].height == 539
        designs = t["sp2_unit_designs"]
        assert designs.schema == catalogue.schema and designs.head(catalogue.height).equals(catalogue)
        if locked:
            assert row["design_id"] == 1183 and designs.equals(catalogue)
        else:
            assert row["design_id"] == 1264 and designs.height == catalogue.height + 1
            assert designs.tail(1).select(
                "designer_id", "display_type_id", "unit_type_id", "unit_type", "countermeasures", "cost",
            ).row(0) == (7, 8, 8, 3, 3, 21_000_000.0)
    # End the staged wars to isolate fulfillment from subsequent order reviews.
    for war_id, actor in enumerate(buyers, 1):
        peace = SP2MilitaryAction(f"ai_fiscal_{actor}", "offer_peace", actor, war_id=war_id)
        assert execute_military_action(game.state, peace).accepted
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "ordered")).accepted
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    restored = start(SessionRequest(tmp_path, "ordered", PLAYER, None), services)
    for branch in game, restored:
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    finished = None
    for day in range(1, 121):
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        _same(game.state, restored.state)
        t = game.state.tables
        if t["sp2_production_queue"].height:
            continue
        finished = finished or day
        new = t["sp2_units"].join(original, on="unit_id", how="anti").filter(
            pl.col("owner_id") == buyers[0], pl.col("design_id") == row["design_id"]
        )
        groups = new.join(t["sp2_unit_groups"], on=["owner_id", "group_id"])
        assert groups["qty"].sum() == 25
        if groups["status"].is_in([0, 1, 2]).all():
            assert groups["region_id"].min() > 0
            break
    else:
        pytest.fail(f"Order still pending or undeployed after 120 days, finished={finished}")
    assert finished == forecast
    if 12 in buyers:
        assert _lot(t) in (0, 1, 2)
        assert finished == (65 if locked else 93)
    print("DELIVERY", buyers, builder, finished, day, len(t), "tables matched")


def test_new_coalition_makes_the_previous_foreign_supplier_an_opponent(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "183"), services)
    war = SP2MilitaryAction("ai_fiscal_77", "declare_war", 77, target_country_id=183)
    assert not game.execute(war).accepted
    assert execute_military_action(game.state, war).accepted
    assert 87 in game.state.tables["sp2_wars"]["defending_side"].item().to_list()
    _withdraw_fighters(game, 183)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "supplier")).accepted
    branch = start(SessionRequest(tmp_path, "supplier", PLAYER, None), services)
    for current in (game, branch):
        assert current.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(7):
        game.advance(0.6)
        for _ in range(6):
            branch.advance(0.1)
        _same(game.state, branch.state)
    assert 77 in dict(game.state.globals["sp2_scheduled_countries"])
    assert "sp2_production_queue" not in game.state.tables


def test_catalogue_prices_through_custom_design_creation(tmp_path, monkeypatch):
    from sp2_importer.design_prices import DESIGN_FIELDS

    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    state = game.state
    original = state.tables["sp2_unit_designs"]
    # Isolate valuation from the historic unlocks of the original designers.
    state.update_table("sp2_country_research", pl.DataFrame([research_record(184, (10.0,) * 125)]))
    for item in original.iter_rows(named=True):
        result = create_custom_unit_design(
            state, 184, item["unit_type_id"], "Test", {name: item[name] for name in DESIGN_FIELDS},
        )
        assert result.accepted, (item["design_id"], result.reason)
    actual = state.tables["sp2_unit_designs"]
    assert actual.schema == original.schema and actual.head(original.height).equals(original)
    assert actual["design_id"].n_unique() == actual.height == 2 * original.height
    columns = ["unit_type", "display_type_id", "unit_type_id", "cost", *DESIGN_FIELDS]
    assert actual.tail(original.height).select(columns).equals(original.select(columns))
    print("CATALOGUE", original.height, "matching prices, characteristics and types")


def _source(orders):
    if not orders:
        return "none"
    order, = orders
    if order.lot:
        return "used"
    return "foreign" if order.builder else "new" if order.prototype else "domestic"


def test_all_managed_buyers_in_isolated_opening_conflicts(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    countries = game.state.tables["sp2_countries"].filter("activated")["id"]
    buyers = sorted(set(countries) - {184})
    assert len(buyers) == 193
    outcomes = Counter()
    baseline = Counter()
    changes = Counter()
    naval = {}
    regions = game.state.tables["sp2_regions"]
    legacy = regions.drop("coastal_node")
    for actor in buyers:
        # Use a fresh checkpoint each time because restore transfers mutable state.
        state = GameState()
        state.restore_checkpoint(game.state.create_checkpoint())
        state.globals["sp2_scheduled_countries"] = [(actor, state.time.total_minutes / 1440)]
        state.update_table("sp2_wars", pl.DataFrame({
            "war_id": [1], "is_active": [True], "declared_minute": [0],
            "master_attacking": [actor], "master_defending": [184],
            "attacking_side": [[actor]], "defending_side": [[184]],
            "attacker_wants_peace": [False], "defender_wants_peace": [True],
        }))
        # Keep the original land and air matrix as a paired control. The
        # only difference is the presence of verified coastal metadata.
        state.update_table("sp2_regions", legacy)
        previous = list(wartime_orders(state))
        state.update_table("sp2_regions", regions)
        orders = list(wartime_orders(state))
        assert len(orders) <= 1 and len(previous) <= 1
        baseline[_source(previous)] += 1
        if previous != orders:
            changes[_source(previous), _source(orders)] += 1
        if not orders:
            outcomes["none"] += 1
            continue
        order, = orders
        assert order.actor == actor and order.principal == f"ai_fiscal_{actor}"
        if order.lot:
            stock = state.tables["sp2_units"].filter(pl.col("unit_id") == order.lot)
            design = stock["design_id"].item()
        else:
            design = order.design
        if order.prototype:
            kind = order.prototype.kind
        else:
            catalogue = state.tables["sp2_unit_designs"]
            kind = catalogue.filter(pl.col("design_id") == design)["unit_type_id"].item()
        if kind == 9 or 13 <= kind <= 19:
            naval[actor] = (kind, order.qty, order.lot, order.design)
        result = execute_acquisition(state, order)
        assert result.accepted, (actor, order, result)
        if order.lot:
            assert 184 != game.state.tables["sp2_units"].filter(pl.col("unit_id") == order.lot)["owner_id"].item()
            outcomes["used"] += 1
        else:
            assert state.tables["sp2_production_queue"]["destination_country_id"].item() == actor
            if order.prototype:
                print("DESIGN", actor, order, flush=True)
                assert state.tables["sp2_unit_designs"].height == game.state.tables["sp2_unit_designs"].height + 1
            outcomes["foreign" if order.builder else "new" if order.prototype else "domestic"] += 1
    # The naval branch now competes with land and air for coastal buyers.
    # Pin the seller lots and domestic designs as well as overall counts.
    assert naval == {
        **dict.fromkeys((64, 84, 101, 110, 140, 150), (13, 5, 9478, 0)),
        94: (15, 5, 9339, 0),
        70: (13, 1, 0, 1215), 138: (13, 1, 0, 725), 141: (15, 5, 0, 914),
        177: (13, 1, 0, 1217), 181: (13, 5, 0, 714),
    }
    assert baseline == {"used": 43, "domestic": 10, "new": 5, "none": 135}
    assert changes == {
        ("used", "none"): 1, ("used", "used"): 7, ("none", "domestic"): 4,
        ("new", "none"): 2, ("domestic", "domestic"): 1,
    }
    assert outcomes == {"used": 42, "domestic": 14, "new": 3, "none": 134}
    assert game.state.tables["sp2_selling_units"].height == 540
    print("PURCHASE MATRIX", len(buyers), dict(outcomes))
