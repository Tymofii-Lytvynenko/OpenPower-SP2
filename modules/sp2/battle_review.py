"""Managed battle decisions based on the installed matchup table."""

from collections.abc import Iterator
from collections.abc import Set as AbstractSet
from dataclasses import dataclass

import polars as pl
from sp2.authority import foreign_principal
from sp2.systems.battle_orders import battle_options, battle_types, side_members
from sp2.systems.treaty_access import active_war_pairs
from src.shared.state import GameState


@dataclass(frozen=True, slots=True)
class Withdrawal:
    principal: str
    country: int
    arena_id: int
    strategy_id: int


def matchups(state: GameState) -> dict[tuple[int, int], bool]:
    """SDK GArena::TargetScore lines 302–310. Missing pairs never imply zero efficiency."""
    table = state.tables.get("sp2_combat_efficiency")
    keys = ["attacker_type_id", "target_type_id"]
    if table is None or not {*keys, "gun_efficiency", "missile_efficiency"} <= set(table.columns):
        return {}
    gun = pl.col("gun_efficiency")
    missile = pl.col("missile_efficiency")
    observed = table.filter(
        pl.struct(keys).is_unique(), gun.is_finite(), missile.is_finite(), gun >= 0, missile >= 0,
    ).select(*keys, ((gun > 0) | (missile > 0)).alias("effective"))
    return {(source, target): effective for source, target, effective in observed.iter_rows()}


def ineffective(matrix: dict[tuple[int, int], bool], own: AbstractSet[int], enemy: AbstractSet[int]) -> bool:
    return bool(own and enemy) and all(matrix.get((a, b)) is False for a in own for b in enemy)


def _retreat_strategy(state: GameState, region: int) -> int | None:
    options = battle_options(state.tables, region)
    strategies = [row["strategy_id"] for row in options if row.get("retreat") is True]
    if len(strategies) != 1:
        return None
    strategy = strategies[0]
    if type(strategy) is not int or strategy <= 0:
        return None
    return strategy if sum(row["strategy_id"] == strategy for row in options) == 1 else None


def _can_order(positions: pl.DataFrame, arena_id: int, cid: int, side: str, live: set[int]) -> bool:
    current = positions.filter((pl.col("arena_id") == arena_id) & (pl.col("country_id") == cid))
    return (
        live.issubset(current["unit_type_id"])
        and not current["is_retreating"].any()
        and (current["side"] == side).fill_null(False).all()
    )


def _should_withdraw(
    matrix: dict[tuple[int, int], bool], own: set[int], enemy: set[int], side: str,
) -> bool:
    if not ineffective(matrix, own, enemy):
        return False
    # In a mutual stalemate the attacker can disengage without handing
    # the region to a force that cannot hurt the defenders.
    return side == "attacker" or any(matrix.get((a, b)) for a in enemy for b in own)


def _arena_orders(
    state: GameState, arena: dict, scheduled: set[int], positions: pl.DataFrame,
    hostile: set[tuple[int, int]], matrix: dict[tuple[int, int], bool],
) -> Iterator[Withdrawal]:
    attackers = side_members(arena, "attacker")
    defenders = side_members(arena, "defender")
    candidates = scheduled & (attackers | defenders)
    if not candidates or attackers & defenders or not attackers or not defenders:
        return
    strategy = _retreat_strategy(state, arena["region_id"])
    if strategy is None:
        return
    types = {cid: battle_types(state, arena, cid)[0] for cid in sorted(attackers | defenders)}
    if not all(types.values()):
        return
    for cid in sorted(candidates):
        principal = foreign_principal(state, cid)
        opponents = defenders if cid in attackers else attackers
        if not principal or any((cid, other) not in hostile for other in opponents):
            continue
        side = "attacker" if cid in attackers else "defender"
        enemy = {kind for other in opponents for kind in types[other]}
        if _should_withdraw(matrix, types[cid], enemy, side) and _can_order(
            positions, arena["arena_id"], cid, side, types[cid]
        ):
            yield Withdrawal(principal, cid, arena["arena_id"], strategy)


def review_battles(state: GameState, scheduled: set[int]) -> Iterator[Withdrawal]:
    """Use a country's normal review and the same retreat strategy as the player."""
    arenas = state.tables.get("sp2_combat_arenas")
    positions = state.tables.get("sp2_arena_unit_positions")
    if (
        not scheduled or state.time.is_paused or state.globals.get("sp2_foreign_management") is not True
        or arenas is None or positions is None or positions.is_empty()
        or not {"arena_id", "country_id", "side", "unit_type_id", "is_retreating"} <= set(positions.columns)
    ):
        return
    active = arenas.filter("is_active")
    if active.is_empty():
        return
    hostile = active_war_pairs(state.tables.get("sp2_wars"))
    matrix = matchups(state)
    if not hostile or not matrix:
        return
    for arena in active.sort("arena_id").iter_rows(named=True):
        yield from _arena_orders(state, arena, scheduled, positions, hostile, matrix)
