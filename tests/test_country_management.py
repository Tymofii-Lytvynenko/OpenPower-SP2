"""Exercise foreign administrations through the same provider as native sessions."""

from copy import deepcopy
from pathlib import Path

import polars as pl
import pytest
from sp2.client_presentation import contribute_client_presentation
from sp2.country_management import (
    CONFLICT_CLOCK,
    PARTNERSHIP_INTERVAL,
    SUSPENDED_REVIEWS,
    ManageForeignCountries,
    validate_management,
)
from sp2.domestic import DomesticAction, dispatch_domestic
from sp2.economy_orders import TradeAction
from sp2.interactive import start
from sp2.pilot import DAY, INCOME_TAX, TAX_COOLDOWN_DAYS, feedback
from sp2.session_host import SP2HeadlessSession
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config
from test_sp2_p0_p1 import _synthetic_session_state


@pytest.fixture
def world(tmp_path):
    config = _config(Path(__file__).resolve().parents[1], tmp_path)
    services = headless_services(config)
    state = _synthetic_session_state()
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.lit(0.9).alias("budget_expense_ratio_tourism"),
            pl.lit(-5000.0).alias("available_money"),
        ),
    )
    game = SP2HeadlessSession.create(
        state, services=services, player_id=PLAYER, player_country_id=1
    )
    game.save(tmp_path / "sp2", "seed")

    def resume(slot="seed"):
        return start(SessionRequest(tmp_path, slot, PLAYER, None), services)

    return resume


def test_foreign_administration_review_and_deterministic_continuation(world):
    session = world()
    assert session.execute(ManageForeignCountries(PLAYER, True)).accepted
    data = session.state.globals
    assert data["sp2_controller_countries"] == {PLAYER: 1, "ai_fiscal_2": 2}
    assert not session.execute(
        DomesticAction("ai_fiscal_2", 2, "personal_income_tax", 0.1)
    ).accepted
    assert session.execute(TradeAction(PLAYER, 1, "propose", 2, give_cash=5)).accepted
    assert session.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    assert not session.execute(ManageForeignCountries(PLAYER, False)).accepted
    session.advance(0.1)
    assert session.execute(ActionSaveGame(PLAYER, "partial")).accepted
    restored = world("partial")
    assert restored.state.time.is_paused
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    for game in session, restored:
        game.advance(0.5)
        assert game.state.tables["sp2_trade_offers"]["status"].item() == "rejected"
        assert game.state.tables["sp2_countries"][
            "budget_expense_ratio_tourism"
        ].to_list() == [0.9, 0.88, 0.9]
        assert game.state.globals["sp2_fiscal_review_diagnostics"]["accepted"] == 1
    assert restored.execute(ActionSaveGame(PLAYER, "reviewed")).accepted
    second = world("reviewed")
    assert second.execute(ActionSetPaused(PLAYER, False)).accepted
    for game in session, second:
        game.advance(18)
    assert session.state.tables.keys() == second.state.tables.keys()
    for name, frame in session.state.tables.items():
        assert frame.equals(second.state.tables[name]), name
    assert (
        session.state.globals["sp2_controllers"]
        == second.state.globals["sp2_controllers"]
    )
    assert second.execute(ActionSetPaused(PLAYER, True)).accepted
    assert second.execute(ManageForeignCountries(PLAYER, False)).accepted
    assert second.state.globals["sp2_controller_countries"] == {PLAYER: 1}
    assert not second.state.globals["sp2_controllers"]


@pytest.mark.parametrize("mode", ["manual", "managed", "suspended"])
@pytest.mark.parametrize(
    ("principal", "country"),
    [
        ("extra", 1),
        ("extra", 2),
        ("ai_fiscal_1", 1),
        ("ai_dip_2", 2),
        ("extra", 999),
    ],
)
def test_orphan_grant_cannot_survive_restore_or_change_of_management(
    world, mode, principal, country
):
    game = world()
    if mode != "manual":
        assert game.execute(ManageForeignCountries(PLAYER, True)).accepted
    if mode == "suspended":
        assert game.execute(ManageForeignCountries(PLAYER, False)).accepted
    data = game.state.globals
    data["sp2_controller_countries"][principal] = country
    before = deepcopy(data)
    assert not game.execute(ManageForeignCountries(PLAYER, mode != "managed")).accepted
    assert data == before
    with pytest.raises(ValueError, match="Free play"):
        validate_management(game.state)
    assert game.execute(ActionSaveGame(PLAYER, "extra")).accepted
    with pytest.raises(ValueError, match="Free play"):
        world("extra")
    assert world().state.globals["sp2_controller_countries"] == {PLAYER: 1}


def test_reject_invalid_management_requests_and_grant_collisions(world):
    game = world()
    for actor, value in ((PLAYER, 1), ("ai_fiscal_2", True), (PLAYER, False)):
        assert not game.execute(ManageForeignCountries(actor, value)).accepted
    game.state.globals["sp2_controller_countries"]["ai_fiscal_2"] = 1
    before = deepcopy(game.state.globals)
    assert not game.execute(ManageForeignCountries(PLAYER, True)).accepted
    assert game.state.globals == before


@pytest.mark.parametrize("idle_days", [0, 29, 30, 31, 91])
def test_restarting_management_preserves_fiscal_limits_and_skips_missed_reviews(
    world, idle_days
):
    game = world()
    actor = "ai_fiscal_2"
    assert game.execute(ManageForeignCountries(PLAYER, True)).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.6)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    entry = deepcopy(game.state.globals["sp2_controllers"][actor])
    assert entry["pilot"]["until"]
    assert entry["pilot"]["changes"] == 1
    assert game.execute(ManageForeignCountries(PLAYER, False)).accepted
    if idle_days:
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
        game.advance(0.6 * idle_days)
        assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "stopped")).accepted
    restored = world("stopped")
    for session in game, restored:
        data = session.state.globals
        assert data["sp2_controller_countries"] == {PLAYER: 1}
        assert not data["sp2_controllers"]
        assert session.execute(ManageForeignCountries(PLAYER, True)).accepted
        current = data["sp2_controllers"][actor]
        assert SUSPENDED_REVIEWS not in data
        assert current["pilot"] == entry["pilot"]
        assert current["config"]["decisions"] == entry["config"]["decisions"]
        assert current["config"]["next_minute"] == (
            entry["config"]["next_minute"] + idle_days // 30 * 30 * DAY
        )
        validate_management(session.state)


@pytest.mark.parametrize(
    "fault", ["player", "grant", "queue", "due", "decisions", "policy"]
)
def test_invalid_suspension_cannot_restore_or_activate_foreign_control(world, fault):
    game = world()
    assert game.execute(ManageForeignCountries(PLAYER, True)).accepted
    assert game.execute(ManageForeignCountries(PLAYER, False)).accepted
    data = game.state.globals
    saved = data[SUSPENDED_REVIEWS]
    entry = saved["2"]
    if fault == "player":
        saved["1"] = saved.pop("2")
    elif fault == "grant":
        data["sp2_controller_countries"]["ai_fiscal_2"] = 2
    elif fault == "queue":
        entry["pending"] = [{"player_id": PLAYER}]
    elif fault == "due":
        entry["next_minute"] = game.state.time.total_minutes + 31 * DAY
    elif fault == "decisions":
        entry["decisions"] = True
    else:
        entry["pilot"]["until"][INCOME_TAX] = 10**9
    before = deepcopy(data)
    assert not game.execute(ManageForeignCountries(PLAYER, True)).accepted
    assert data == before
    assert game.execute(ActionSaveGame(PLAYER, "bad-suspension")).accepted
    with pytest.raises(ValueError, match="suspended fiscal reviews"):
        world("bad-suspension")


@pytest.mark.parametrize("enabled", [True, False])
def test_explicit_setup_takes_precedence_but_cannot_override_saved_grants(
    world, tmp_path, monkeypatch, enabled
):
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    if enabled:
        monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "0")
    else:
        monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    option = contribute_client_presentation().ui.setup.new_game_toggle
    assert option.default is not enabled

    def create(request, services):
        assert request.selection == "1"
        return SP2HeadlessSession.load(tmp_path / "sp2", "seed", services=services)

    monkeypatch.setattr("sp2.interactive._create", create)
    session = start(
        SessionRequest(tmp_path, None, PLAYER, option.encode("1", enabled)), services
    )
    assert session.state.time.is_paused
    expected = {PLAYER: 1, "ai_fiscal_2": 2} if enabled else {PLAYER: 1}
    assert session.state.globals["sp2_controller_countries"] == expected
    assert session.execute(ActionSaveGame(PLAYER, "new")).accepted
    restored = start(
        SessionRequest(tmp_path, "new", PLAYER, option.encode("2", not enabled)),
        services,
    )
    assert restored.state.globals["sp2_controller_countries"] == expected
    assert restored.state.time.is_paused


@pytest.mark.parametrize(
    "selection", [":ai", "1:", "1:other", "1:ai:manual", "-1:manual"]
)
def test_invalid_new_game_options_fail_before_import(tmp_path, selection):
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    with pytest.raises(ValueError, match="Invalid Free Play selection"):
        start(SessionRequest(tmp_path, None, PLAYER, selection), services)


def test_launch_setting_applies_only_to_new_worlds(world, tmp_path, monkeypatch):
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))

    def create(*_):
        return SP2HeadlessSession.load(tmp_path / "sp2", "seed", services=services)

    monkeypatch.setattr("sp2.interactive._create", create)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_RESUME", raising=False)
    option = contribute_client_presentation().ui.setup.new_game_toggle
    assert option.default is True
    for selection in ("1", None, option.encode("1", option.default)):
        session = start(SessionRequest(tmp_path, None, PLAYER, selection), services)
        assert session.state.time.is_paused
        assert session.state.globals["sp2_foreign_management"] is True
        assert session.state.globals["sp2_controller_countries"] == {
            PLAYER: 1,
            "ai_fiscal_2": 2,
        }
        assert set(session.state.globals["sp2_controllers"]) == {"ai_fiscal_2"}
    assert not world().state.globals.get("sp2_controllers")
    assert session.execute(ActionSaveGame(PLAYER, "configured")).accepted
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "0")
    assert contribute_client_presentation().ui.setup.new_game_toggle.default is False
    assert set(world("configured").state.globals["sp2_controllers"]) == {"ai_fiscal_2"}
    assert not start(
        SessionRequest(tmp_path, None, PLAYER, "1"), services
    ).state.globals.get("sp2_controllers")


@pytest.mark.parametrize("field", ["profile", "future", "ceiling", "cooldown"])
def test_malformed_policy_state_does_not_survive_restore(world, field):
    session = world()
    assert session.execute(ManageForeignCountries(PLAYER, True)).accepted
    pilot = session.state.globals["sp2_controllers"]["ai_fiscal_2"]["pilot"]
    now = session.state.time.total_minutes
    pilot["until"]["budget_expense_ratio_infra"] = (
        now + 4 * 1440 * pilot["profile"]["cooldown_days"]
    )
    validate_management(session.state)
    if field == "profile":
        pilot["profile"]["social"] = True
    elif field == "future":
        pilot["last_changed_minute"] = now + 1
    elif field == "ceiling":
        pilot["allocation_ceiling"] = False
    else:
        pilot["until"]["budget_expense_ratio_infra"] += 1
    with pytest.raises(ValueError, match="Free play"):
        validate_management(session.state)


def test_managed_invitation_survives_checkpoint_and_requires_consent(world):
    game = world()
    assert game.execute(ManageForeignCountries(PLAYER, True)).accepted
    order = SP2DiplomaticAction(
        player_id=PLAYER,
        actor_country_id=1,
        action_type="create_treaty",
        target_country_id=2,
    )
    assert game.execute(order).accepted
    assert not game.execute(order).accepted
    assert game.state.globals["sp2_player_proposals"] == [0]
    assert game.execute(ActionSaveGame(PLAYER, "proposal")).accepted
    restored = world("proposal")
    assert not restored.state.tables["sp2_treaties"]["is_active"].item()
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    restored.advance(48)
    assert restored.state.tables["sp2_treaties"]["is_active"].item()
    assert not restored.state.globals["sp2_player_proposals"]


@pytest.mark.parametrize(
    "key", ["country", "principal", "grant", "queue", "objective", "unknown"]
)
def test_checkpoint_cannot_borrow_authority(world, key):
    session = world()
    assert session.execute(ManageForeignCountries(PLAYER, True)).accepted
    data = session.state.globals
    entry = data["sp2_controllers"]["ai_fiscal_2"]
    if key == "country":
        entry["config"]["country_id"] = 1
    elif key == "principal":
        entry["config"]["player_id"] = PLAYER
    elif key == "grant":
        data["sp2_controller_countries"]["ai_fiscal_2"] = 1
    elif key == "queue":
        entry["pending"] = [{"player_id": PLAYER}]
    elif key == "objective":
        entry["config"]["objective"] = "research"
    else:
        data["sp2_controllers"]["unexpected"] = entry
    with pytest.raises(ValueError, match="Free play"):
        validate_management(session.state)
    assert session.execute(ActionSaveGame(PLAYER, "invalid")).accepted
    with pytest.raises(ValueError, match="Free play"):
        world("invalid")


def test_rejected_income_tax_retry_survives_restore_without_unbounded_cooldowns(world):
    session = world()
    assert session.execute(ManageForeignCountries(PLAYER, True)).accepted
    state = session.state
    actor = "ai_fiscal_2"
    pilot = state.globals["sp2_controllers"][actor]["pilot"]
    now = state.time.total_minutes
    pilot["last"] = {
        "minute": now,
        "country": 2,
        "choice": {"field": INCOME_TAX, "value": 1.5},
    }
    state.current_actions = [DomesticAction(actor, 2, INCOME_TAX, 1.5)]
    dispatch_domestic(state)
    feedback(state)
    state.current_actions = []
    assert not pilot["last"]["result"]["accepted"]
    expires = now + 4 * TAX_COOLDOWN_DAYS * DAY
    assert pilot["until"][INCOME_TAX] == expires
    validate_management(state)
    assert session.execute(ActionSaveGame(PLAYER, "tax-retry")).accepted
    restored = world("tax-retry")
    saved = restored.state.globals["sp2_controllers"][actor]["pilot"]
    assert saved["until"][INCOME_TAX] == expires
    assert restored.execute(ManageForeignCountries(PLAYER, False)).accepted
    assert restored.execute(ManageForeignCountries(PLAYER, True)).accepted
    saved = restored.state.globals["sp2_controllers"][actor]["pilot"]
    assert saved["until"][INCOME_TAX] == expires
    saved["until"][INCOME_TAX] += 1
    with pytest.raises(ValueError, match="Free play"):
        validate_management(restored.state)


@pytest.mark.parametrize(
    "corrupt", [None, {}, {"1": 0}, {"2": True}, {"2": -1}, {"2": 10**9}]
)
def test_conflict_review_cursors_are_bound_to_grants_and_validated_after_restore(
    world, corrupt
):
    session = world()
    assert session.execute(ManageForeignCountries(PLAYER, True)).accepted
    state = session.state
    assert state.globals[CONFLICT_CLOCK] == {
        "2": state.time.total_minutes + PARTNERSHIP_INTERVAL
    }
    state.globals[CONFLICT_CLOCK] = corrupt
    with pytest.raises(ValueError, match="conflict review"):
        validate_management(state)
    assert session.execute(ActionSaveGame(PLAYER, "bad-clock")).accepted
    with pytest.raises(ValueError, match="conflict review"):
        world("bad-clock")


def test_old_foreign_roster_never_silently_acquires_a_conflict_clock(world):
    game = world()
    assert game.execute(ManageForeignCountries(PLAYER, True)).accepted
    del game.state.globals[CONFLICT_CLOCK]
    assert game.execute(ActionSaveGame(PLAYER, "legacy-management")).accepted
    restored = world("legacy-management")
    assert restored.state.globals["sp2_foreign_management"] is True
    assert CONFLICT_CLOCK not in restored.state.globals
    assert restored.execute(ManageForeignCountries(PLAYER, False)).accepted
    assert restored.execute(ManageForeignCountries(PLAYER, True)).accepted
    assert restored.state.globals[CONFLICT_CLOCK] == {
        "2": restored.state.time.total_minutes + PARTNERSHIP_INTERVAL
    }
