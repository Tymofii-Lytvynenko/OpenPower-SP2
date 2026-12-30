"""Compare installed USA captures with two untouched Free Play sessions."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import polars as pl
from sp2 import economic_events
from sp2.interactive import start
from sp2.systems import sp2_military
from sp2.treasury import trace_event
from src.server.session import headless_services
from src.shared.actions import ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config
from world_endurance import saves, world

from sp2_importer.comparison import trajectory_errors
from sp2_importer.discovery import discover_sp2_installation

FIELDS = (
    "population", "gdp_value", "budget_revenue_tax", "available_money",
    "budget_revenue_exports", "resource_import_total", "human_development", "gvt_approval",
)
USA = 184
PAIR = ["country_a", "country_b"]
Observation = tuple[float, Path, pl.DataFrame, pl.DataFrame]


def _observations(folder: Path) -> list[Observation]:
    dates = []
    for source in folder.glob("usa_day*.gss"):
        client = saves.inspect_sp2_save(source.with_suffix(".gsc"))
        server = saves.inspect_sp2_save(source)
        assert client.is_valid and server.is_valid and client.version == server.version == 7
        assert client.player_country_id == USA
        stamp = saves.parse_server_save_block(source.read_bytes()).game_time_days
        tables = world(source).tables
        countries = tables["sp2_countries"].select("id", *FIELDS).sort("id")
        assert countries.height == countries["id"].n_unique() == 194
        dates.append((stamp, source, countries, tables["sp2_relations"].select(*PAIR, "relation")))
    dates.sort(key=lambda entry: entry[0])
    assert len(dates) >= 2 and dates[0][1].name == "usa_day0.gss"
    return dates


def _measure(reference: pl.DataFrame, actual: pl.DataFrame) -> list[float]:
    assert actual["id"].equals(reference["id"])
    errors = []
    for key in FIELDS:
        ref, sim = reference[key].cast(pl.Float64), actual[key].cast(pl.Float64)
        assert ref.null_count() == sim.null_count() == 0 and ref.is_finite().all() and sim.is_finite().all()
        assert ref.abs().sum() > 0
        errors.append(100 * (sim - ref).abs().sum() / ref.abs().sum())
    return errors


def _settlements(history: pl.DataFrame | None, start: int, end: int) -> list[tuple]:
    # Read each day's new entries before the rolling fiscal history evicts them.
    if history is None:
        return []
    rows = history.filter(
        pl.col("country_id") == USA,
        pl.col("commit_minute").is_between(start, end, closed="right"),
    ).select("commit_minute", "elapsed_days", "before", "after")
    for field in ("elapsed_days", "before", "after"):
        assert not rows[field].null_count() and rows[field].is_finite().all(), field
    assert (rows["elapsed_days"] > 0).all()
    return rows.rows()


def _relations(opening, reference, current):
    _, (metrics,) = trajectory_errors(opening, reference, current.select(*PAIR, "relation"), PAIR)
    assert metrics["matched"] == metrics["union"] == 194 * 193 // 2
    return metrics["median_abs"], metrics["absolute"] / metrics["matched"]


def _usa_cash(frame: pl.DataFrame) -> float:
    return frame.filter(pl.col("id") == USA)["available_money"].item()


def _advance_interval(session, days, controller_count):
    state = session.state
    settlements = []
    apply_event = economic_events.apply_random_event
    buy_used = sp2_military.buy_used_unit

    def observe_event(world_state, event, country, *args, **kwargs):
        with trace_event(world_state, category="economic", event=event) as postings:
            result = apply_event(world_state, event, country, *args, **kwargs)
        local = postings[0].filter(pl.col("id") == USA)
        if local.height:
            print("EVENT", controller_count, world_state.time.total_minutes, event, country,
                  round(local["delta"].item() / 1e9, 6))
        return result

    def observe_purchase(world_state, buyer, unit, qty, **kwargs):
        with trace_event(world_state, category="market", event="used_unit") as postings:
            result = buy_used(world_state, buyer, unit, qty, **kwargs)
        local = postings[0].filter(pl.col("id") == USA)
        if local.height:
            assert result[0] and abs(postings[0]["delta"].sum()) < 0.01
            print("MARKET", controller_count, world_state.time.total_minutes, buyer, unit, qty,
                  round(local["delta"].item() / 1e9, 6))
        return result

    # Observe production dispatch without changing draws, decisions or posted amounts.
    with (
        patch.object(economic_events, "apply_random_event", observe_event),
        patch.object(sp2_military, "buy_used_unit", observe_purchase),
    ):
        for _ in range(days):
            before = state.time.total_minutes
            session.advance(0.6)
            settlements.extend(_settlements(
                state.tables.get("sp2_fiscal_history"), before, state.time.total_minutes
            ))
    return settlements


def compare(profile: Path, observations: list[Observation], managed: bool) -> None:
    origin, source, opening, opening_pairs = observations[0]
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    with patch.dict(os.environ, OPENPOWER_SP2_SAVE=str(source), OPENPOWER_SP2_FOREIGN_MANAGEMENT=str(int(managed))):
        session = start(SessionRequest(profile, None, PLAYER, str(USA)), services)
    state = session.state
    controllers = state.globals.get("sp2_controllers", {})
    active = set(state.tables["sp2_countries"].filter("activated")["id"])
    expected = active - {USA} if managed else set()
    assert {entry["config"]["country_id"] for entry in controllers.values()} == expected
    assert state.globals["sp2_player_country_id"] == USA
    assert session.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    start_minute = state.time.total_minutes
    elapsed = 0
    previous_ref = previous_cash = _usa_cash(opening)
    for stamp, _, ref, pairs in observations:
        # The original save can be mid-day. Do not advance past its last complete day.
        target = int(stamp - origin)
        settlements = _advance_interval(session, target - elapsed, len(expected))
        elapsed = target
        assert state.time.total_minutes == start_minute + target * 1440
        actual = state.tables["sp2_countries"].select("id", *FIELDS).sort("id")
        if target == 0:
            assert actual.equals(opening)
        errors = _measure(ref, actual)
        gap = (actual["available_money"] - ref["available_money"]) / 1e9
        cash, observed = _usa_cash(actual), _usa_cash(ref)
        booked = sum(after - prior for _, _, prior, after in settlements)
        for minute, days, prior, after in settlements:
            print("SETTLEMENT", len(expected), minute, round(days, 6), round((after - prior) / 1e9, 6))
        median, mean = _relations(opening_pairs, pairs, state.tables["sp2_relations"])
        approval = actual["gvt_approval"] - ref["gvt_approval"]
        print("INTERVAL", len(expected), target, len(settlements),
              round((observed - previous_ref) / 1e9, 6), round(booked / 1e9, 6),
              round((cash - previous_cash - booked) / 1e9, 6),
              round(approval.abs().median(), 6), round(approval.filter(ref["id"] == USA).item(), 6),
              round(median, 6), round(mean, 6), flush=True)
        previous_ref, previous_cash = observed, cash
        print(
            "RESULT", len(expected), round(stamp, 3), target, *(round(x, 4) for x in errors),
            round(gap.sum(), 3), round(gap.abs().sum(), 3), round(gap.filter(ref["id"] == USA).item(), 3),
            flush=True,
        )


if __name__ == "__main__":
    installed = _observations(discover_sp2_installation().mod_dir / "save")
    print("EVENT controllers minute event origin_country us_delta_bn")
    print("MARKET controllers minute buyer unit quantity us_delta_bn")
    print("SETTLEMENT controllers minute days us_posting_bn")
    print("INTERVAL controllers complete_days postings us_observed_bn us_budget_bn us_other_bn",
          "approval_median_abs us_approval_gap relation_median_abs relation_mean_abs")
    print("RESULT controllers captured_day complete_days", *FIELDS, "cash_gap_bn absolute_cash_gap_bn us_cash_gap_bn")
    for enabled in (False, True):
        with TemporaryDirectory(prefix="SP2-comparison-") as folder:
            compare(Path(folder), installed, enabled)
