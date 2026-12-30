import polars as pl
import pytest
from fidelity_checks import direction
from sp2.systems.sp2_diplomacy import SP2DiplomacySystem
from sp2.treasury import adjust_balance, balance_changes
from test_controller_host import scenario

from sp2_importer.gdb_adapter import relation_history


def test_balanced_transfer_and_missing_country():
    state = scenario()
    before = state.tables["sp2_countries"]
    adjust_balance(state, 1, -17.0)
    adjust_balance(state, 2, 17.0)
    after = state.tables["sp2_countries"]
    entries = balance_changes(before, after, day=2.0, category="transfer", event="test")
    assert entries["delta"].sum() == 0
    assert entries.select("source", "recipient", "amount").rows() == [
        (1, None, 17.0),
        (None, 2, 17.0),
    ]
    with pytest.raises(ValueError):
        balance_changes(
            before, after.head(1), day=2.0, category="transfer", event="invalid"
        )


def test_material_direction_separates_unchanged():
    metrics = direction(
        pl.DataFrame(
            {
                "base": [0.0] * 4,
                "ref": [1.0, -1.0, 0.0, 0.001],
                "sim": [0.0, -1.0, 1.0, 0.0],
            }
        )
    )
    assert metrics["changed"] == 2
    assert metrics["changed_agree"] == metrics["unchanged_agree"] == 1
    assert metrics["max"] == 1.0


def test_history_uses_lower_triangle(tmp_path):
    path = tmp_path / "relations.tsv"
    path.write_text("ID\tCOUNTRY_1\tCOUNTRY_2\n1\t\t44\n2\t-3\t\n")
    assert relation_history(path, 2) == {(1, 2): -3.0}
    with pytest.raises(ValueError):
        relation_history(path, 3)


def test_expected_target_refresh_and_convergence():
    state = scenario()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(9).alias("gvt_type"),
        pl.lit(0.5).alias("country_economic_model"),
        *(
            pl.lit(False).alias(field)
            for field in (
                "emigration_closed",
                "freedom_of_speech",
                "freedom_of_demonstration",
                "child_labor",
            )
        ),
        pl.Series("internal_laws", [[False] * 9] * 2),
        *(
            pl.Series(k, [[], []], dtype=pl.List(pl.Int64))
            for k in (
                "religion_ids",
                "language_ids",
                "illegal_language_ids",
                "illegal_religion_ids",
            )
        ),
    )
    state.tables["sp2_relations"] = pl.DataFrame(
        {
            "country_a": [1],
            "country_b": [2],
            "history_modifier": [-5.0],
            "relation": [0.0],
        }
    )
    state.tables["sp2_treaties"] = pl.DataFrame(
        schema={
            "treaty_type": pl.Int64,
            "side_a_active": pl.List(pl.Int64),
            "is_active": pl.Boolean,
        }
    )
    system = SP2DiplomacySystem()
    state.globals["sp2_relation_epoch"] = 5.0
    state.globals["sp2_game_time_days"] = 6.0
    system.update(state, 0.0)
    frame = state.tables["sp2_relations"]
    assert frame["expected_relation"][0] == 50.0
    assert frame["relation"][0] == pytest.approx(50.0 / 3650)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        (pl.col("id") == 1).alias("child_labor")
    )
    state.globals["sp2_game_time_days"] = 7.0
    system.update(state, 0.0)
    assert state.tables["sp2_relations"]["expected_relation"][0] == 40.0


def test_event_trace_has_counterparties_without_checkpoint_state():
    from sp2.treasury import trace_event

    state = scenario()
    state.time.total_minutes = 720
    old = dict(state.globals)
    with trace_event(state, category="transfer", event="sale-1") as log:
        adjust_balance(state, 1, -2.0)
        adjust_balance(state, 2, 2.0)
    assert log[0].select("day", "source", "recipient", "delta").rows() == [
        (0.5, 1, 2, -2.0),
        (0.5, 1, 2, 2.0),
    ]
    assert state.globals == old
