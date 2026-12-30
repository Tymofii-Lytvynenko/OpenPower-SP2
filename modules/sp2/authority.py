"""Country authority shared by local and controller-issued actions."""

from dataclasses import fields
from math import isfinite

from src.shared.actions import GameAction
from src.shared.state import GameState


def known_country(state: GameState, country: int) -> bool:
    countries = state.tables.get("sp2_countries")
    return (
        type(country) is int
        and country > 0
        and countries is not None
        and "id" in countries
        and countries["id"].eq(country).sum() == 1
    )


def authorized(state: GameState, player: str, country: int) -> bool:
    grants = state.globals.get("sp2_controller_countries")
    # Standalone fixtures and local sandbox games have no controller roster.
    if not isinstance(player, str) or not known_country(state, country):
        return False
    if grants is None:
        return player == "player"
    return (
        isinstance(grants, dict)
        and bool(player.strip())
        and type(grants.get(player)) is int
        and grants.get(player) == country
    )


def foreign_principal(state: GameState, country: int) -> str | None:
    """A country grant alone never opts a player or a legacy pilot into Free Play."""
    data = state.globals
    if (
        data.get("sp2_foreign_management") is not True
        or type(country) is not int
        or country == data.get("sp2_player_country_id")
    ):
        return None
    principal = f"ai_fiscal_{country}"
    registry = data.get("sp2_controllers")
    entry = registry.get(principal) if isinstance(registry, dict) else None
    config = entry.get("config") if isinstance(entry, dict) else None
    if (
        not isinstance(config, dict)
        or config.get("player_id") != principal
        or type(config.get("country_id")) is not int
        or config["country_id"] != country
        or config.get("objective") != "pilot"
        or not authorized(state, principal, country)
    ):
        return None
    countries = state.tables["sp2_countries"]
    if "activated" not in countries or not countries["activated"].filter(
        countries["id"] == country
    ).item():
        return None
    return principal


def valid_parameters(action: GameAction) -> bool:
    """Reject malformed transport values before coercion or any domain writes."""
    for spec in fields(action):
        value = getattr(action, spec.name)
        if spec.type in ("int", int):
            minimum = -1 if spec.name == "specific_target" else 0
            if type(value) is not int or not minimum <= value < 2**63:
                return False
        elif (
            spec.type in ("str", str)
            and not isinstance(value, str)
            or spec.type in ("bool", bool)
            and type(value) is not bool
        ):
            return False
        elif spec.type in ("float", float):
            if (
                type(value) not in (float, int)
                or not 0 < value < 2**63
                or not isfinite(value)
            ):
                return False
        elif (
            spec.name == "design_specs"
            and value is not None
            and (
                not isinstance(value, dict)
                or not all(
                    isinstance(k, str) and type(v) is int and 0 <= v < 2**63
                    for k, v in value.items()
                )
            )
        ):
            return False
    return True
