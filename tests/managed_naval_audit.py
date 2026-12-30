"""Opt-in fleet accounting for the five-year managed Free Play checkpoint."""

import json
import os
from collections import Counter
from pathlib import Path
from shutil import copytree

import polars as pl
from sp2.interactive import start
from sp2.systems import sp2_combat, sp2_military, sp2_production_and_market
from sp2.systems.sp2_combat_tables import UNIT_CATEGORY_NAVAL
from sp2.systems.sp2_military_status import STATUS_READY_TO_DEPLOY
from src.server.session import headless_services
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def _naval_designs(tables):
    return tables["sp2_unit_designs"].join(
        tables["sp2_unit_type_defs"].filter(pl.col("category") == UNIT_CATEGORY_NAVAL),
        left_on="unit_type_id", right_on="id", how="semi",
    )["design_id"]


def _navy(tables):
    return (
        tables["sp2_units"]
        .filter(pl.col("design_id").is_in(_naval_designs(tables).implode()))
        .select("unit_id", "owner_id", "group_id", "design_id", "qty")
    )


class FleetLedger:
    """Observe accepted transfers, deliveries and damage on just one continuation."""

    def __init__(self, monkeypatch):
        self.recording = True
        self.entries = Counter()
        purchase = sp2_military.buy_used_unit
        delivery = sp2_production_and_market._ship_completed_units
        damage = sp2_combat._apply_unit_hp_damage

        def buy(state, buyer, unit_id, qty, **kwargs):
            before = state.tables["sp2_units"]
            result = purchase(state, buyer, unit_id, qty, **kwargs)
            if result[0] and self.recording:
                row = before.filter(pl.col("unit_id") == unit_id).row(0, named=True)
                self.entries["trade", row["design_id"], row["owner_id"], buyer] += min(qty, row["qty"])
            return result

        def ship(state, destination, design, qty, **kwargs):
            result = delivery(state, destination, design, qty, **kwargs)
            if result and self.recording:
                self.entries["build", design, 0, destination] += qty
            return result

        def hit(unit, hp_damage, unit_hp):
            lost = damage(unit, hp_damage, unit_hp)
            if lost and self.recording:
                self.entries["loss", unit["design_id"], unit["owner_id"], 0] += lost
            return lost

        monkeypatch.setattr(sp2_military, "buy_used_unit", buy)
        monkeypatch.setattr(sp2_production_and_market, "_ship_completed_units", ship)
        monkeypatch.setattr(sp2_combat, "_apply_unit_hp_damage", hit)

    def write(self, root, tables):
        designs = set(_naval_designs(tables))
        rows = [[*key, qty] for key, qty in sorted(self.entries.items()) if key[1] in designs]
        (root / "naval_flows.json").write_text(json.dumps(rows), encoding="utf-8")


def _quantities(fleet):
    return Counter({
        (owner, design): qty for owner, design, qty in
        fleet.group_by("owner_id", "design_id").agg(pl.col("qty").sum()).iter_rows()
    })


def test_naval_accounting_after_five_years(tmp_path, monkeypatch):
    source = Path(os.environ["OPENPOWER_MANAGED_SLOT"])
    assert (source / "meta.json").is_file() and (source / "tables").is_dir()
    copytree(source, tmp_path / "sp2" / "saves" / "managed")
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    first = start(SessionRequest(tmp_path, None, PLAYER, "1"), services).state
    last = start(SessionRequest(tmp_path, "managed", PLAYER, None), services).state
    assert last.time.is_paused and last.globals["sp2_player_country_id"] == 1
    assert last.time.total_minutes - first.time.total_minutes == 1826 * 1440
    initial, final = _navy(first.tables), _navy(last.tables)
    assert initial["unit_id"].is_unique().all() and final["unit_id"].is_unique().all()
    # A final roster cannot reveal ships bought or built and later destroyed.
    flows = json.loads((source.parents[2] / "naval_flows.json").read_text(encoding="utf-8"))
    expected = _quantities(initial)
    totals, losses = Counter(), Counter()
    for kind, design, seller, buyer, qty in flows:
        assert kind in {"trade", "build", "loss"} and qty > 0
        assert (seller == 0) == (kind == "build") and (buyer == 0) == (kind == "loss")
        assert seller != buyer
        totals[kind] += qty
        if seller:
            expected[seller, design] -= qty
        if buyer:
            expected[buyer, design] += qty
        if kind == "loss":
            losses[seller] += qty
    assert expected == _quantities(final)
    print("NAVAL FLOWS", dict(totals), "by owner", dict(sorted(losses.items())))
    assert (initial["qty"].sum(), final["qty"].sum()) == (6288, 4976)
    assert totals == {"build": 16, "trade": 26, "loss": 1328}
    assert final.join(initial, on=["unit_id", "owner_id"], how="anti").height == 7
    arenas = last.tables["sp2_combat_arenas"].filter(pl.col("region_id") == 0)
    # The arena counts losses by side. A coalition's losses cannot all be
    # charged to the lead country. Check the two allies as one group here.
    coalition = frozenset({86, 184})
    recorded = Counter()
    for row in arenas.iter_rows(named=True):
        for side in ("attacker", "defender"):
            principal = row[side + "_country_id"]
            members = set(row[side + "_countries"]) | {principal}
            assert len(members) == 1 or members == coalition
            recorded[coalition if principal in coalition else principal] += row[side + "_losses"][UNIT_CATEGORY_NAVAL]
    losses[coalition] = sum(losses.pop(owner, 0) for owner in coalition)
    assert arenas.height == 35 and sum(losses.values()) == 1328
    assert recorded == losses
    offers = initial.join(first.tables["sp2_selling_units"], on="unit_id", how="semi")
    withdrawn = offers.join(last.tables["sp2_selling_units"], on="unit_id", how="anti")
    deployed = (
        final.join(withdrawn, on=["unit_id", "owner_id"], how="semi")
        .join(last.tables["sp2_unit_groups"], on=["group_id", "owner_id"], validate="m:1")
    )
    assert (offers.height, withdrawn.height, deployed.height) == (41, 16, 10)
    assert deployed["region_id"].eq(0).all() and not deployed["status"].eq(STATUS_READY_TO_DEPLOY).any()
    print("NAVAL AUDIT", arenas.height, "sea battles,", sum(losses.values()), "losses,", deployed.height, "fielded stacks")
