"""Free Play's optional foreign administrations never receive the human grant."""

from dataclasses import asdict, dataclass
from math import isfinite

from sp2.authority import authorized
from sp2.controllers import Controller
from sp2.diplomatic_pilot import DiplomaticProfile
from sp2.pilot import DAY, enable, fiscal_profile, fiscal_wait_minutes
from src.shared.actions import GameAction
from src.shared.headless import ActionOutcome
from src.shared.state import GameState

REVIEW_DAYS = 30
PARTNERSHIP_INTERVAL = DiplomaticProfile().cooldown_days * DAY
DEVELOPMENT_INTERVAL = PARTNERSHIP_INTERVAL
CONFLICT_CLOCK = "sp2_next_conflict_reviews"
SUSPENDED_REVIEWS = "sp2_suspended_fiscal_reviews"


@dataclass
class ManageForeignCountries(GameAction):
    enabled: bool


def _eligible(state: GameState) -> list[int]:
    countries = state.tables["sp2_countries"]
    player = state.globals["sp2_player_country_id"]
    if not {"activated", "available_money", "budget_revenue_tax"} <= set(
        countries.columns
    ):
        return []
    return sorted(
        country
        for country, active in countries.select("id", "activated").iter_rows()
        if active and country != player
    )


def configure(state: GameState, action: ManageForeignCountries) -> ActionOutcome:
    data = state.globals
    owner = data["sp2_player_country_id"]
    if action.player_id != data["sp2_player_id"] or not authorized(
        state, action.player_id, owner
    ):
        return ActionOutcome(False, "Missing player grant")
    if type(action.enabled) is not bool or not state.time.is_paused:
        return ActionOutcome(False, "Pause before changing country management")
    if action.enabled == data.get("sp2_foreign_management", False):
        return ActionOutcome(False, "Country management already set")
    try:
        validate_management(state)
    except ValueError as exc:
        return ActionOutcome(False, str(exc))

    grants = dict(data["sp2_controller_countries"])
    if not action.enabled:
        # Retain policy history without keeping principals or executable intents.
        suspended = {}
        for name, entry in data["sp2_controllers"].items():
            country = grants.pop(name)
            suspended[str(country)] = {
                "next_minute": entry["config"]["next_minute"],
                "decisions": entry["config"]["decisions"],
                "pilot": entry["pilot"],
            }
        data[SUSPENDED_REVIEWS] = suspended
        data.update(
            sp2_controller_countries=grants,
            sp2_controllers={},
            sp2_foreign_management=False,
        )
        return ActionOutcome(True, "Foreign administrations stopped")

    countries = _eligible(state)
    if not countries or data.get("sp2_controllers"):
        return ActionOutcome(False, "No available foreign administrations")
    # Register off-state so a failed grant cannot leave a partially managed world.
    staged = GameState(tables={"sp2_countries": state.tables["sp2_countries"]})
    staged.globals["sp2_controller_countries"] = grants
    staged.time.total_minutes = state.time.total_minutes
    for index, country in enumerate(countries):
        name = f"ai_fiscal_{country}"
        if name in grants:
            return ActionOutcome(False, "Country already has a management grant")
        grants[name] = country
        enable(staged, name, country, fiscal_profile(country, {}), REVIEW_DAYS)
        entry = staged.globals["sp2_controllers"][name]
        config = entry["config"]
        if SUSPENDED_REVIEWS in data:
            saved = data[SUSPENDED_REVIEWS][str(country)]
            # Keep the original monthly slot without replaying missed decisions.
            now = state.time.total_minutes
            due = saved["next_minute"]
            missed = len(range(due, now + 1, config["interval_minutes"]))
            config["next_minute"] = due + missed * config["interval_minutes"]
            config["decisions"] = saved["decisions"]
            entry["pilot"] = saved["pilot"]
        else:
            # Spread first reviews over the month to avoid a world-wide action burst.
            config["next_minute"] = (
                state.time.total_minutes + (1 + index % REVIEW_DAYS) * DAY
            )
    data.pop(SUSPENDED_REVIEWS, None)
    data.setdefault("sp2_next_development_review", state.time.total_minutes)
    data.setdefault("sp2_next_membership_review", state.time.total_minutes + PARTNERSHIP_INTERVAL)
    data.setdefault(CONFLICT_CLOCK, {
        str(country): state.time.total_minutes + PARTNERSHIP_INTERVAL for country in countries
    })
    data.update(
        sp2_controller_countries=grants,
        sp2_controllers=staged.globals["sp2_controllers"],
        sp2_foreign_management=True,
    )
    return ActionOutcome(True, "Foreign administrations started")


def _valid_entry(state: GameState, name: str, country: int, entry: dict) -> bool:
    config = Controller(**entry["config"])
    # Free Play consumes its own intents in the same step. A saved queue would
    # otherwise let a checkpoint inject commands outside this policy.
    return (
        set(entry) == {"config", "pending", "pilot"}
        and entry["pending"] == []
        and config.player_id == name
        and config.country_id == country
        and config.objective == "pilot"
        and config.interval_minutes == REVIEW_DAYS * DAY
        and state.time.total_minutes
        < config.next_minute
        <= state.time.total_minutes + REVIEW_DAYS * DAY
        and authorized(state, name, country)
        and _valid_policy(entry["pilot"], country, state.time.total_minutes)
    )


def _valid_suspension(state: GameState, countries: list[int]) -> bool:
    saved = state.globals[SUSPENDED_REVIEWS]
    now = state.time.total_minutes
    grants = state.globals.get("sp2_controller_countries", {})
    if not countries or not isinstance(saved, dict) or set(saved) != set(map(str, countries)):
        return False
    try:
        for country in countries:
            entry = saved[str(country)]
            if (
                f"ai_fiscal_{country}" in grants
                or set(entry) != {"next_minute", "decisions", "pilot"}
                or type(entry["next_minute"]) is not int
                or not 0 < entry["next_minute"] <= now + REVIEW_DAYS * DAY
                or type(entry["decisions"]) is not int
                or entry["decisions"] < 0
                or not _valid_policy(entry["pilot"], country, now)
            ):
                return False
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
        return False
    return True


def _valid_policy(pilot: dict, country: int, now: int) -> bool:
    profile = asdict(fiscal_profile(country, {}))
    ceiling = pilot.get("allocation_ceiling", 0.0)
    return (
        pilot["profile"] == profile
        and all(
            type(pilot["profile"][key]) is type(value) for key, value in profile.items()
        )
        and all(type(pilot[k]) is int and pilot[k] >= 0 for k in ("changes", "reviews"))
        and pilot["changes"] <= profile["max_changes"]
        and all(
            type(t) is int
            and 0 <= t <= now + fiscal_wait_minutes(field, profile["cooldown_days"], accepted=False)
            for field, t in pilot["until"].items()
        )
        and (
            pilot["last_changed_minute"] is None
            or (
                type(pilot["last_changed_minute"]) is int
                and 0 <= pilot["last_changed_minute"] <= now
            )
        )
        and type(ceiling) in (float, int)
        and isfinite(ceiling)
        and ceiling >= 0
    )


def _valid_grants(state: GameState, registry: dict) -> bool:
    # An extra grant survives suspension because no controller owns it.
    # Check the complete principal set even when the registry is empty.
    data = state.globals
    player = data.get("sp2_player_id")
    grants = data.get("sp2_controller_countries")
    return (
        isinstance(grants, dict)
        and authorized(state, player, data.get("sp2_player_country_id"))
        and player not in registry
        and set(grants) == {player, *registry}
    )


def validate_management(state: GameState) -> None:
    data = state.globals
    enabled = data.get("sp2_foreign_management", False)
    registry = data.get("sp2_controllers", {})
    if type(enabled) is not bool or not isinstance(registry, dict):
        raise ValueError("Invalid Free play management configuration")
    for review in ("development", "membership"):
        key = f"sp2_next_{review}_review"
        if key in data:
            due = data[key]
            if type(due) is not int or not 0 <= due <= state.time.total_minutes + PARTNERSHIP_INTERVAL:
                raise ValueError(f"Invalid {review} review cursor")
    if CONFLICT_CLOCK in data:
        deadlines = data[CONFLICT_CLOCK]
        if (
            not isinstance(deadlines, dict)
            or set(deadlines) != {str(country) for country in _eligible(state)}
            or any(type(due) is not int or not 0 <= due <= state.time.total_minutes + PARTNERSHIP_INTERVAL
                   for due in deadlines.values())
        ):
            raise ValueError("Invalid conflict review cursors")
    if SUSPENDED_REVIEWS in data and (enabled or not _valid_suspension(state, _eligible(state))):
        raise ValueError("Invalid suspended fiscal reviews")
    if not _valid_grants(state, registry):
        raise ValueError("Invalid Free play country grants")
    if not enabled and not registry:
        return
    expected = {f"ai_fiscal_{country}": country for country in _eligible(state)}
    if not enabled or not expected or set(registry) != expected.keys():
        raise ValueError("Free play requires an authorized foreign roster")
    for name, country in expected.items():
        try:
            if _valid_entry(state, name, country, registry[name]):
                continue
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError) as exc:
            raise ValueError("Invalid Free play controller") from exc
        raise ValueError("Invalid Free play controller")
