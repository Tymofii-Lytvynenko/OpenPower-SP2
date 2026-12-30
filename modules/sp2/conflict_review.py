"""Foreign conflict decisions on scheduled turns in managed Free Play."""

from dataclasses import dataclass
from math import isfinite
from typing import NotRequired, TypedDict, cast

import polars as pl
from sp2.authority import authorized, foreign_principal
from sp2.country_borders import land_borders
from sp2.country_management import CONFLICT_CLOCK, PARTNERSHIP_INTERVAL
from sp2.military_orders import declaration_blocker
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_random_events import real32
from sp2.systems.treaty_access import active_allies, active_war_pairs, allied_value
from sp2.treaty_responses import observed_relations
from sp2.war_positions import commitment_score, forces, scheduled_turns
from src.shared.state import GameState


@dataclass(frozen=True, slots=True)
class Review:
    ties: dict[int, dict[int, float]]
    values: dict[int, float]
    strength: dict[int, float]
    readiness: dict[int, float]
    aggression: float
    interests: set[tuple[int, int]] | None

    def sufficient_force(self, own: float, opposition: float) -> bool:
        confidence = real32(0.25 + real32(1 - self.aggression))
        return own > real32(confidence * opposition)

    def willing(self, actor: int, target: int) -> bool:
        """SDK sp2_declare_war.cpp:58–102,135–149. A missing route earns no bonus."""
        if not self.sufficient_force(
            self.values.get(actor, 0.0), self.values.get(target, 0.0)
        ):
            return False
        if actor not in self.readiness or target not in self.readiness:
            return False
        # Only a nuclear-ready target can reduce the starting score to zero.
        # Positive evidence already suffices without inferring a capital route.
        if self.readiness[target] < 1 or self.readiness[actor] >= 1:
            return True
        if (
            actor in self.strength
            and target in self.strength
            and self.strength[actor] >= self.strength[target]
        ):
            return True
        others = sorted(self.ties.keys() - {actor, target})
        own, other = self.ties[actor], self.ties[target]
        if any(cid not in own or cid not in other for cid in others):
            return False
        support = opposition = 0.0
        for cid in others:
            support = real32(support + own[cid])
            opposition = real32(opposition + other[cid])
        return support >= opposition

    def accepts(self, cid: int, invited: list[int], target: int) -> bool:
        """SDK sp2_ai.cpp:2777–2855. New requests have no pressure members."""
        others = [partner for partner in sorted(invited) if partner != cid]
        ties = self.ties[cid]
        if (
            not others
            or target not in ties
            or any(other not in ties for other in others)
        ):
            return False
        affinity = 0.0
        for other in others:
            affinity = real32(affinity + ties[other])
        limit = real32(-90 + real32(real32(affinity / len(others)) * 0.5))
        limit = real32(limit + real32(20 * self.aggression))
        if ties[target] > max(-100.0, min(100.0, limit)):
            return False
        total = 0.0
        for partner in sorted(invited):
            total = real32(total + self.values.get(partner, 0.0))
        return total >= self.values.get(target, 0.0)


def _evidence(state: GameState, due: set[int]) -> Review | None:
    tables = state.tables
    countries = tables.get("sp2_countries")
    relations = tables.get("sp2_relations")
    level = cast(object, state.globals.get("sp2_ai_aggressiveness"))
    fields = {"id", "activated", "military_strength", "nuclear_ready", "gvt_type"}
    if (
        countries is None
        or not fields.issubset(countries.columns)
        or countries["id"].n_unique() != countries.height
        or relations is None
        or not {"country_a", "country_b", "relation"}.issubset(relations.columns)
        or not isinstance(level, (int, float))
        or isinstance(level, bool)
        or not 0 <= level <= 1
        or "sp2_treaties" not in tables
    ):
        return None
    wars = tables.get("sp2_wars")
    if relations.filter(
        pl.col("relation") < -60,
        pl.col("country_a").is_in(due) | pl.col("country_b").is_in(due),
    ).is_empty() and (wars is None or wars.is_empty()):
        return None
    valuations = forces(tables)
    if valuations is None or any(
        not isfinite(value) for value in valuations.total.values()
    ):
        return None
    active = countries.filter("activated")
    ids = set(cast(list[int], active["id"].to_list()))
    observed = observed_relations(relations, ids)
    ties = {
        cid: {
            other: real32(score)
            for other, score in observed.get(cid, {}).items()
            if other in ids and -100 <= score <= 100
        }
        for cid in sorted(ids)
    }
    strength = active.filter(
        pl.col("military_strength").is_finite(), pl.col("military_strength") >= 0
    )
    readiness = active.filter(pl.col("nuclear_ready").is_between(-1, 1))
    return Review(
        ties,
        valuations.total,
        dict(strength.select("id", "military_strength").iter_rows()),
        dict(readiness.select("id", "nuclear_ready").iter_rows()),
        real32(level),
        _strategic_targets(state),
    )


class _Conflict(TypedDict):
    war_id: int
    attacking_side: list[int]
    defending_side: list[int]
    master_attacking: int
    master_defending: int
    is_active: bool
    settled_minute: NotRequired[int | None]


class _Settlement(TypedDict):
    war_id: int
    minute: int
    recovered: bool


def _settlement(
    state: GameState,
    pair: tuple[int, int],
    ident: int,
    settled: int | None = None,
) -> _Settlement | None:
    raw = cast(object, state.globals.setdefault("sp2_conflict_recovery", {}))
    if not isinstance(raw, dict):
        return None
    memory = cast(dict[str, object], raw)
    key = f"{pair[0]}:{pair[1]}"
    entry = memory.get(key)
    now = state.time.total_minutes
    if isinstance(entry, dict):
        record = cast(dict[str, object], entry)
        minute = record.get("minute")
        if (
            type(record.get("war_id")) is int
            and record["war_id"] == ident
            and type(minute) is int
            and 0 <= minute <= now
            and type(record.get("recovered")) is bool
        ):
            return cast(_Settlement, entry)

    events = cast(object, state.globals.get("sp2_war_events", []))
    if not isinstance(events, list):
        return None
    dates: list[int] = [settled] if type(settled) is int and 0 <= settled <= now else []
    for event in cast(list[object], events):
        if not isinstance(event, dict):
            continue
        data = cast(dict[str, object], event)
        minute = data.get("minute")
        if (
            data.get("kind") == "settled"
            and data.get("war_id") == ident
            and (data.get("country"), data.get("other")) in (pair, pair[::-1])
            and type(minute) is int
            and 0 <= minute <= now
        ):
            dates.append(minute)
    if not dates:
        return None
    saved: _Settlement = {"war_id": ident, "minute": max(dates), "recovered": False}
    memory[key] = saved
    return saved


def _latest_conflicts(wars: pl.DataFrame) -> dict[tuple[int, int], _Conflict] | None:
    latest: dict[tuple[int, int], _Conflict] = {}
    for war in cast(list[_Conflict], wars.to_dicts()):
        attackers, defenders = war["attacking_side"], war["defending_side"]
        if (
            type(war["war_id"]) is not int
            or war["war_id"] <= 0
            or not attackers
            or not defenders
            or set(attackers).intersection(defenders)
            or any(type(cid) is not int or cid <= 0 for cid in attackers + defenders)
        ):
            return None
        for a in attackers:
            for b in defenders:
                pair = (min(a, b), max(a, b))
                if pair not in latest or war["war_id"] > latest[pair]["war_id"]:
                    latest[pair] = war
    return latest


def _past_opponents(state: GameState, review: Review) -> set[tuple[int, int]] | None:
    wars = state.tables.get("sp2_wars")
    if wars is None or wars.is_empty():
        return set()
    required = {"war_id", "attacking_side", "defending_side", "is_active"}
    if not required.issubset(wars.columns) or wars["war_id"].n_unique() != wars.height:
        return None
    latest = _latest_conflicts(wars)
    if latest is None:
        return None
    past = set(latest).union((b, a) for a, b in latest)
    active = active_war_pairs(wars)
    for (a, b), war in latest.items():
        if (
            war["is_active"] is not False
            or (a, b) in active
            or (b, a) in active
            or {war.get("master_attacking"), war.get("master_defending")} != {a, b}
        ):
            continue
        # The immediate -100 peace penalty cannot justify a fresh attack.
        # Keep dated evidence after older news leaves the bounded event log.
        entry = _settlement(state, (a, b), war["war_id"], war.get("settled_minute"))
        if entry is None:
            continue
        score = review.ties.get(a, {}).get(b)
        if score is None:
            continue
        if score >= -60 and state.time.total_minutes > entry["minute"]:
            entry["recovered"] = True
        elif score < -60 and entry["recovered"]:
            past.discard((a, b))
            past.discard((b, a))
    return past


def _strategic_targets(state: GameState) -> set[tuple[int, int]] | None:
    # Only imported histories maintain policy-based targets. A legacy table
    # can have an expected_relation column without a verified policy forecast.
    relations = state.tables["sp2_relations"]
    if "history_modifier" not in relations:
        return None
    interests = land_borders(state.tables)
    if "expected_relation" in relations:
        rivals = relations.filter(
            pl.col("relation") < -60,
            pl.col("expected_relation").is_between(-100, -40, closed="left"),
        )
        for a, b in cast(
            list[tuple[int, int]], rivals.select("country_a", "country_b").rows()
        ):
            interests.update(((a, b), (b, a)))
    return interests


def _requests(
    state: GameState,
    review: Review,
    past: set[tuple[int, int]],
    due: set[int],
) -> list[tuple[int, float, int, int]]:
    treaties = state.tables["sp2_treaties"]
    wars = active_war_pairs(state.tables.get("sp2_wars"))
    engaged = {cid for cid, _ in wars}
    requests = []
    for actor in sorted(due.intersection(review.ties)):
        ties = review.ties[actor]
        options = [
            cid
            for cid, score in ties.items()
            if score < -60 and (actor, cid) not in past
        ]
        if not options or actor in engaged:
            continue
        allies = active_allies(treaties, actor)
        threats = {enemy for member, enemy in wars if member in allies}
        # SDK sp2_declare_war.cpp:18–56 prioritizes an ally's conflict.
        # Follow the source comment's minimum rather than its reversed assignment.
        choices = []
        for cid in options:
            aid = cid in threats and ties[cid] < real32(
                -90 + real32(20 * review.aggression)
            )
            if cid in allies or (cid in engaged and not aid):
                continue
            # A transient observer reaction alone cannot justify a distant war.
            if (
                not aid
                and review.interests is not None
                and (actor, cid) not in review.interests
            ):
                continue
            choices.append((0 if aid else 1, ties[cid], actor, cid))
        if choices:
            requests.append(min(choices))
    return requests


def _coalition(
    state: GameState,
    review: Review,
    actor: int,
    target: int,
    unavailable: set[int],
    past: set[tuple[int, int]],
) -> tuple[int, ...]:
    """SDK sp2_ai.cpp:337–372. Only independently authorized foreign partners may consent."""
    treaties = state.tables["sp2_treaties"]
    opposition = real32(allied_value(treaties, review.values, target))
    total = review.values[actor]
    invited = [actor]
    candidates = sorted(
        (-affinity, cid)
        for cid, affinity in review.ties[actor].items()
        if affinity >= -20 and review.ties[cid].get(target, 0) <= -80
    )
    allies = active_allies(treaties, target)
    for _, cid in candidates:
        if total >= opposition:
            break
        if (
            review.values.get(cid, 0.0) <= 0
            or (review.interests is not None and (cid, target) not in review.interests)
            or cid in unavailable
            or cid in allies
            or (cid, target) in past
            or not foreign_principal(state, cid)
            or declaration_blocker(state.tables, cid, target)
        ):
            continue
        invited.append(cid)
        total = real32(total + review.values.get(cid, 0.0))
    committed = (
        actor,
        *(cid for cid in invited[1:] if review.accepts(cid, invited, target)),
    )
    # Recruitment already anticipates the defender's allies. Apply the same
    # risk tolerance to the actual commitments before starting a wider war.
    available = real32(sum(review.values[cid] for cid in committed))
    if not review.sufficient_force(available, opposition):
        return ()
    countries = state.tables["sp2_countries"]
    # Sparse legacy scenarios cannot project a fiscal position. Once either
    # input is modeled, require a complete forecast before accepting a launch.
    if "gvt_stability_expected" in countries or "budget_revenue_tax" in countries:
        score = commitment_score(countries, actor, available, opposition)
        if score is None or score < 0.5:
            return ()
    return committed


def _last_peace(state: GameState) -> dict[int, int]:
    """Use durable settlement dates, with public news for older saves."""
    wars = state.tables.get("sp2_wars")
    if wars is None or not {
        "is_active",
        "war_id",
        "attacking_side",
        "defending_side",
    } <= set(wars.columns):
        return {}
    legacy = {
        item.get("war_id"): item.get("minute")
        for item in cast(
            list[dict[str, int | str]], state.globals.get("sp2_war_events", [])
        )
        if item.get("kind") == "settled" and type(item.get("minute")) is int
    }
    last: dict[int, int] = {}
    for war in cast(list[_Conflict], wars.filter(~pl.col("is_active")).to_dicts()):
        minute = war.get("settled_minute")
        if minute is None:
            minute = cast(int | None, legacy.get(war["war_id"]))
        if type(minute) is int and minute >= 0:
            for cid in (war["attacking_side"] or []) + (war["defending_side"] or []):
                last[cid] = max(minute, last.get(cid, 0))
    return last


def review_conflicts(state: GameState) -> None:
    data = state.globals
    clocks = data.get(CONFLICT_CLOCK)
    if (
        data.get("sp2_foreign_management") is not True
        or state.time.is_paused
        or not isinstance(clocks, dict)
    ):
        return
    turns = scheduled_turns(state)
    due = {
        cid
        for cid, minute in turns.items()
        if type(clocks.get(str(cid))) is int
        and 0 <= clocks[str(cid)] <= minute <= state.time.total_minutes
        and foreign_principal(state, cid) is not None
    }
    player = cast(object, data.get("sp2_player_id"))
    country = cast(object, data.get("sp2_player_country_id"))
    if (
        not due
        or not isinstance(player, str)
        or type(country) is not int
        or not authorized(state, player, country)
    ):
        return
    last_peace = _last_peace(state)
    due = {
        cid
        for cid in due
        if cid not in last_peace or turns[cid] >= last_peace[cid] + PARTNERSHIP_INTERVAL
    }
    if not due:
        return
    # Commit each cursor before any transaction can rebind the globals dictionary.
    for cid in sorted(due):
        clocks[str(cid)] = turns[cid] + PARTNERSHIP_INTERVAL
    review = _evidence(state, due)
    if review is None:
        return
    past = _past_opponents(state, review)
    if past is None:
        return
    _commit_requests(state, review, past, due, turns, last_peace)


def _commit_requests(
    state: GameState,
    review: Review,
    past: set[tuple[int, int]],
    due: set[int],
    turns: dict[int, int],
    last_peace: dict[int, int],
) -> None:
    engaged = {cid for cid, _ in active_war_pairs(state.tables.get("sp2_wars"))}
    assigned: set[int] = set()
    requests = _requests(state, review, past, due)
    for _, _, actor, target in sorted(
        requests, key=lambda request: (turns[request[2]], request)
    ):
        if actor in assigned or target in assigned or not review.willing(actor, target):
            continue
        principal = foreign_principal(state, actor)
        if not principal or declaration_blocker(state.tables, actor, target):
            continue
        recovering = {
            cid
            for cid, end in last_peace.items()
            if turns[actor] < end + PARTNERSHIP_INTERVAL
        }
        initiators = _coalition(
            state, review, actor, target, engaged | assigned | recovering, past
        )
        if not initiators:
            continue
        result = execute_military_action(
            state,
            SP2MilitaryAction(principal, "declare_war", actor, target),
            initiators=initiators,
        )
        if result.accepted:
            pairs = active_war_pairs(state.tables.get("sp2_wars"))
            assigned.update({cid for cid, _ in pairs} - engaged)
            assigned.update((actor, target))
