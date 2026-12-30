import polars as pl
from sp2.politics_panels import election_date
from sp2.service_records import _election_reports
from sp2.systems.sp2_politics_system import SP2PoliticsSystem
from src.shared.state import GameState


def world():
    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1],
                    "activated": [True],
                    "gvt_type": [9],
                    "gvt_approval": [0.25],
                    "gvt_stability": [0.7],
                    "budget_expense_ratio_government": [0.5],
                    "pop_political_ideology": [0.6],
                    "country_political_ideology": [0.2],
                    "leader_party_id": [101],
                    "next_election_day": [100.0],
                }
            ),
            "sp2_parties": pl.DataFrame(
                {
                    "party_id": [101, 102],
                    "country_id": [1, 1],
                    "status": [1, 1],
                    "percentage": [0.6, 0.4],
                    "political_ideology": [0.2, 0.6],
                    "gvt_type": [9, 9],
                    "in_power": [True, False],
                }
            ),
        }
    )


def test_only_executed_cycles_are_recorded_and_bounded():
    state = world()
    politics = SP2PoliticsSystem()
    state.globals["sp2_game_time_days"] = 99.0
    politics.update(state, 0)
    assert "sp2_election_history" not in state.tables
    for index in range(10):
        state.globals["sp2_game_time_days"] = 100.0 + index * 1460
        politics.update(state, 0)
    history = state.tables["sp2_election_history"]
    assert history.height == 8
    assert history["simulation_day"].to_list() == [
        100.0 + i * 1460 for i in range(2, 10)
    ]
    assert (
        history["resulting_leader"][-1]
        == state.tables["sp2_countries"]["leader_party_id"].item()
    )
    assert history["scheduled_day"].to_list() == history["simulation_day"].to_list()


def test_election_news_freezes_capital_and_winner_without_backfilling_legacy_data():
    state = world()
    state.globals.update(sp2_game_time_days=100.0, sp2_party_labels={"201": "A", "202": "B"})
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(pl.lit(7).alias("capital_id"))
    state.tables["sp2_cities"] = pl.DataFrame({"id": [7], "longitude": [30.0], "latitude": [60.0]})
    state.tables["sp2_parties"] = state.tables["sp2_parties"].with_columns(pl.Series("name_id", [201, 202]))
    state.tables["sp2_election_history"] = pl.DataFrame({
        "country_id": [1], "simulation_day": [10.0], "scheduled_day": [9.5],
        "previous_leader": [102], "resulting_leader": [101],
    })
    SP2PoliticsSystem().update(state, 0)
    state.tables["sp2_cities"] = state.tables["sp2_cities"].clear()
    state.tables["sp2_parties"] = state.tables["sp2_parties"].clear()
    (old_minute, old), (minute, current) = _election_reports(state)
    assert old_minute == 14400 and old.position is None and "Party #101" in old.message
    assert minute == 144000 and current.position == (30.0, 60.0)
    assert current.message == "B elected" and current.country == 1


def test_missing_parties_or_inactive_countries_never_record_cycle():
    state = world()
    state.globals["sp2_game_time_days"] = 100.0
    state.tables["sp2_parties"] = state.tables["sp2_parties"].head(0)
    SP2PoliticsSystem().update(state, 0)
    assert "sp2_election_history" not in state.tables
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(False).alias("activated")
    )
    state.globals["sp2_game_time_days"] = 100.0
    SP2PoliticsSystem().update(state, 0)
    assert "sp2_election_history" not in state.tables


def test_schedule_uses_live_simulation_day_over_imported_date():
    assert (
        election_date(
            {"gvt_type": 9, "next_election": 643137408000, "next_election_day": 150.0},
            False,
        )
        == "2001-05-31"
    )


def test_no_vote_fallback_is_not_recorded_as_result():
    state = world()
    state.globals["sp2_game_time_days"] = 100.0
    state.tables["sp2_parties"] = state.tables["sp2_parties"].with_columns(
        pl.lit(2).alias("status")
    )
    SP2PoliticsSystem().update(state, 0)
    assert "sp2_election_history" not in state.tables


def test_history_survives_save(tmp_path):
    from pathlib import Path

    from src.server.io.data_load_manager import DataLoader
    from src.server.io.save_writer import SaveWriter
    from src.shared.config import GameConfig

    state = world()
    state.globals["sp2_game_time_days"] = 100.0
    SP2PoliticsSystem().update(state, 0)
    root = Path(__file__).resolve().parents[1]
    config = GameConfig(
        tmp_path,
        module_dirs=[root / "modules"],
        requested_mods=["sp2"],
        profile="elections",
        user_data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
    )
    assert SaveWriter(config).save_game(state, "elections")
    loaded = DataLoader(config).load_save("elections")
    assert loaded.tables["sp2_election_history"].equals(
        state.tables["sp2_election_history"]
    )


def test_calendar_cycle_preserves_null_schedules_and_other_regimes():
    state = world()
    country = state.tables["sp2_countries"].with_columns(
        pl.lit(643137408000).alias("next_election")
    )
    other = country.with_columns(
        pl.lit(2, dtype=pl.Int64).alias("id"),
        pl.lit(None, dtype=pl.Float64).alias("next_election_day"),
    )
    state.tables["sp2_countries"] = pl.concat([country, other])
    candidates = state.tables["sp2_parties"]
    former = candidates.head(1).with_columns(
        pl.lit(6, dtype=pl.Int64).alias("gvt_type"),
        pl.lit(103, dtype=pl.Int64).alias("party_id"),
    )
    state.tables["sp2_parties"] = pl.concat([candidates, former])
    state.globals["sp2_game_time_days"] = 100.25
    SP2PoliticsSystem().update(state, 0)
    assert state.tables["sp2_countries"]["next_election_day"].to_list() == [
        1561.25,
        None,
    ]
    assert state.tables["sp2_parties"].tail(1).equals(former)
    assert state.tables["sp2_election_history"]["resulting_leader"].item() == 102


def test_inconsistent_incumbent_is_not_replaced_by_a_fabricated_result():
    state = world()
    state.globals["sp2_game_time_days"] = 100.0
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(103).alias("leader_party_id")
    )
    parties = state.tables["sp2_parties"]
    SP2PoliticsSystem().update(state, 0)
    assert state.tables["sp2_parties"].equals(parties)
    assert state.tables["sp2_countries"]["leader_party_id"].item() == 103
    assert "sp2_election_history" not in state.tables
