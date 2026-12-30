"""Opt-in bounded diplomatic AI policy. Disabled by default; uses SP2DiplomaticAction only."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from math import isfinite
from types import MappingProxyType
from typing import Any

from sp2.controllers import Controller, queue_command, register_controller
from sp2.pilot import DAY, ledger
from sp2.systems.sp2_diplomacy import (
    TREATY_COMMON_MARKET,
    TREATY_CULTURAL_EXCHANGES,
    TREATY_ECONOMIC_EMBARGO,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_HUMAN_DEV_COLLAB,
    TREATY_NOBLE_CAUSE,
    TREATY_RESEARCH_PARTNERSHIP,
    TREATY_WEAPON_TRADE_EMBARGO,
    SP2DiplomaticAction,
    active_war_pairs,
    pending_treaty_invitations,
)
from sp2.treaty_conditions import (
    DEFAULT_TREATY_CONDITIONS,
    build_country_geo_index,
    country_meets_treaty_conditions,
    normalize_conditions,
)
from src.shared.state import GameState

# Restricted peaceful treaty categories permitted for bounded autonomous diplomacy.
# Military alliances, wars, embargoes, and weapon trade remain excluded from autonomous creation.
ALLOWED_DIPLOMATIC_TREATY_TYPES: tuple[int, ...] = (
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_COMMON_MARKET,
    TREATY_HUMAN_DEV_COLLAB,
    TREATY_CULTURAL_EXCHANGES,
    TREATY_RESEARCH_PARTNERSHIP,
    TREATY_NOBLE_CAUSE,
)

DEESCALATION_TREATY_TYPES: frozenset[int] = frozenset(
    {TREATY_ECONOMIC_EMBARGO, TREATY_WEAPON_TRADE_EMBARGO}
)

Row = Mapping[str, Any]
Scores = Mapping[str, float]


@dataclass(frozen=True)
class DiplomaticProfile:
    """Bounded configuration and safeguards for an autonomous diplomatic controller."""

    diplomacy: float = 1.0
    economy: float = 1.0
    research: float = 1.0
    culture: float = 1.0
    welfare: float = 1.0
    inertia: float = 0.5
    cooldown_days: int = 90
    max_actions: int = 12
    max_active_treaties: int = 24
    min_relation_to_propose: float = -10.0
    min_relation_to_accept: float = -25.0
    withdrawal_relation_floor: float = -50.0
    debt_limit: float = 25.0
    min_stability: float = 0.25
    allowed_treaty_types: tuple[int, ...] = ALLOWED_DIPLOMATIC_TREATY_TYPES

    def __post_init__(self) -> None:
        for name in ("cooldown_days", "max_actions", "max_active_treaties"):
            val = getattr(self, name)
            if type(val) is not int or val < 1:
                raise ValueError(f"Invalid positive integer setting: {name}")
        for name in ("diplomacy", "economy", "research", "culture", "welfare", "inertia", "debt_limit", "min_stability"):
            val = getattr(self, name)
            if type(val) not in (int, float) or not isfinite(val) or val < 0:
                raise ValueError(f"Invalid numeric setting: {name}")
        if self.inertia > 1.0 or self.debt_limit <= 0.0 or self.min_stability > 1.0:
            raise ValueError("Invalid diplomatic safeguard bounds")
        if not self.allowed_treaty_types or any(
            t not in ALLOWED_DIPLOMATIC_TREATY_TYPES for t in self.allowed_treaty_types
        ):
            raise ValueError("Treaty category outside restricted autonomous diplomacy allowlist")

    @classmethod
    def from_defaults(
        cls,
        defaults: Mapping[str, float],
        **overrides: Any,
    ) -> DiplomaticProfile:
        return cls(inertia=float(defaults.get("inertia", 0.5)), **overrides)


def diplomatic_profile(country: int, defaults: Mapping[str, float]) -> DiplomaticProfile:
    return DiplomaticProfile.from_defaults(
        defaults,
        diplomacy=0.9 + 0.1 * (country % 3),
        economy=0.9 + 0.1 * (country % 2),
        research=0.8 + 0.1 * (country % 4),
        culture=0.9 + 0.1 * (country % 3),
        welfare=1.0,
    )


@dataclass(frozen=True)
class DiplomaticCandidate:
    """Proposed diplomatic intent before guardrails and selection."""

    goal: str
    action_type: str  # create_treaty | join_treaty | leave_treaty
    treaty_id: int
    treaty_type: int
    target_country_id: int
    utility: float
    reason: str = ""


@dataclass(frozen=True)
class DiplomaticContext:
    """Read-only snapshot for evaluating one country's diplomatic options."""

    country_id: int
    country_row: Row
    relations_by_partner: Mapping[int, float]
    overall_relation: float
    treaty_rows: tuple[Row, ...]
    hostile_pairs: frozenset[tuple[int, int]]
    active_country_ids: tuple[int, ...]
    country_continents: frozenset[int] = frozenset()
    country_geogroups: frozenset[int] = frozenset()
    partner_rows: Mapping[int, Row] = MappingProxyType({})


def _development(row: Row) -> float:
    value = row.get("human_development")
    return 0.5 if value is None else float(value)


def evaluate_diplomatic(ctx: DiplomaticContext, profile: DiplomaticProfile) -> Scores:
    """Score diplomatic objectives balanced against fiscal capacity, welfare, and personality."""
    row = ctx.country_row
    # Country personality traits (EHE / GSS fields) modulate openness to cooperation.
    individualism = float(row.get("ai_individualism", 0.5) or 0.5)
    cooperation_mod = max(0.5, min(1.5, 1.25 - 0.5 * individualism))

    econ_health = float(row.get("economic_health", 0.5) or 0.5)
    hdi = _development(row)
    approval = float(row.get("gvt_approval", 0.5) or 0.5)
    research_ratio = float(row.get("budget_expense_ratio_research", 0.5) or 0.5)
    rel_deficit = max(0.0, (50.0 - ctx.overall_relation) / 150.0)

    tax = max(1.0, float(row.get("budget_revenue_tax", 1.0) or 1.0))
    book = ledger(row) if {"available_money", "budget_revenue_tax"}.issubset(row) else {"balance": 0.0}
    fiscal_pressure = max(0.0, -book["balance"] / tax)

    return {
        "relations": profile.diplomacy * cooperation_mod * (0.35 + rel_deficit),
        "economy": profile.economy * (1.0 - econ_health + min(0.5, fiscal_pressure * 0.5)),
        "research": profile.research * max(0.15, 1.0 - research_ratio),
        "culture": profile.culture * cooperation_mod * (0.5 * (1.0 - approval) + 0.5 * rel_deficit),
        "welfare": profile.welfare * (1.0 - hdi),
        "deescalation": profile.diplomacy * (0.4 + rel_deficit + min(0.5, fiscal_pressure * 0.5)),
    }


def _treaty_goal(treaty_type: int) -> str:
    if treaty_type in (TREATY_ECONOMIC_PARTNERSHIP, TREATY_COMMON_MARKET):
        return "economy"
    if treaty_type == TREATY_RESEARCH_PARTNERSHIP:
        return "research"
    if treaty_type == TREATY_HUMAN_DEV_COLLAB:
        return "welfare"
    if treaty_type in (TREATY_CULTURAL_EXCHANGES, TREATY_NOBLE_CAUSE):
        return "culture"
    return "relations"


def provide_diplomatic(
    ctx: DiplomaticContext,
    profile: DiplomaticProfile,
    scores: Scores,
) -> list[DiplomaticCandidate]:
    """Generate bounded diplomatic candidates: incoming consent, de-escalation, maintenance, proposals."""
    cid = ctx.country_id
    candidates: list[DiplomaticCandidate] = []
    allowed_set = set(profile.allowed_treaty_types)

    existing_pair_types: set[tuple[int, int]] = set()
    active_count = 0

    for trow in ctx.treaty_rows:
        tid = int(trow["treaty_id"])
        ttype = int(trow["treaty_type"])
        side_a = [int(x) for x in (trow.get("side_a_active") or ())]
        side_b = [int(x) for x in (trow.get("side_b_active") or ())]
        pending = pending_treaty_invitations(trow)
        orig_a = [int(x) for x in (trow.get("side_a_originals") or ())]
        orig_b = [int(x) for x in (trow.get("side_b_originals") or ())]
        members = set(side_a) | set(side_b) | set(pending)
        # Include originals so declined invitations are not re-proposed after cooldown expiry.
        historical_members = members | set(orig_a) | set(orig_b)

        if cid in historical_members:
            for other in historical_members:
                if other != cid:
                    existing_pair_types.add((ttype, other))
        if cid in members and bool(trow.get("is_active", False)) and (cid in side_a or cid in side_b):
            active_count += 1

        # 1. Independent evaluation of incoming pending invitations
        if cid in pending:
            partners = [m for m in (side_a + side_b) if m != cid]
            is_hostile = False
            for m in members:
                if ((cid, m) if cid < m else (m, cid)) in ctx.hostile_pairs:
                    is_hostile = True
                    break
            raw_conds = trow.get("conditions")
            conds = normalize_conditions(raw_conds, strict=False) if raw_conds is not None else DEFAULT_TREATY_CONDITIONS
            eligible = country_meets_treaty_conditions(
                ctx.country_row,
                conds,
                member_countries=members,
                hostile_pairs=ctx.hostile_pairs,
                country_continents=ctx.country_continents,
                country_geogroups=ctx.country_geogroups,
                check_for_relations=True,
            )
            mean_rel = (
                sum(ctx.relations_by_partner.get(m, 0.0) for m in partners) / len(partners)
                if partners
                else 0.0
            )
            if (
                ttype in allowed_set
                and eligible
                and not is_hostile
                and mean_rel >= profile.min_relation_to_accept
                and active_count < profile.max_active_treaties
            ):
                goal = _treaty_goal(ttype)
                util = scores[goal] * (1.0 + max(0.0, (mean_rel + 25.0) / 125.0))
                candidates.append(
                    DiplomaticCandidate(
                        goal=goal,
                        action_type="join_treaty",
                        treaty_id=tid,
                        treaty_type=ttype,
                        target_country_id=partners[0] if partners else 0,
                        utility=round(util, 6),
                        reason="accept_invitation",
                    )
                )
            else:
                candidates.append(
                    DiplomaticCandidate(
                        goal="relations",
                        action_type="leave_treaty",
                        treaty_id=tid,
                        treaty_type=ttype,
                        target_country_id=partners[0] if partners else 0,
                        utility=round(max(0.5, scores["relations"]), 6),
                        reason="decline_invitation",
                    )
                )
            continue

        # 2. Diplomatic de-escalation: withdraw from active embargoes
        if ttype in DEESCALATION_TREATY_TYPES and cid in side_a and bool(trow.get("is_active", False)):
            candidates.append(
                DiplomaticCandidate(
                    goal="deescalation",
                    action_type="leave_treaty",
                    treaty_id=tid,
                    treaty_type=ttype,
                    target_country_id=side_b[0] if side_b else 0,
                    utility=round(scores["deescalation"], 6),
                    reason="deescalate_embargo",
                )
            )
            continue

        # 3. Treaty maintenance / withdrawal if partner became hostile or deeply unfriendly
        if cid in side_a or cid in side_b:
            partners = [m for m in (side_a + side_b) if m != cid]
            if partners:
                worst_rel = min(ctx.relations_by_partner.get(m, 0.0) for m in partners)
                is_hostile = False
                for m in partners:
                    if ((cid, m) if cid < m else (m, cid)) in ctx.hostile_pairs:
                        is_hostile = True
                        break
                if is_hostile or worst_rel < profile.withdrawal_relation_floor:
                    candidates.append(
                        DiplomaticCandidate(
                            goal="relations",
                            action_type="leave_treaty",
                            treaty_id=tid,
                            treaty_type=ttype,
                            target_country_id=partners[0],
                            utility=round(scores["relations"] * 0.9, 6),
                            reason="withdraw_deteriorated_treaty",
                        )
                    )

    # 4. Propose new cooperative treaties when below active cap
    if active_count < profile.max_active_treaties:
        for ttype in profile.allowed_treaty_types:
            goal = _treaty_goal(ttype)
            best_partner = 0
            best_util = -1.0
            for partner in ctx.active_country_ids:
                if partner == cid or (ttype, partner) in existing_pair_types:
                    continue
                if ((cid, partner) if cid < partner else (partner, cid)) in ctx.hostile_pairs:
                    continue
                rel = ctx.relations_by_partner.get(partner, 0.0)
                if rel < profile.min_relation_to_propose:
                    continue
                # Prefer partners with stronger HDI for HumanDevCollab, else better relations.
                partner_bonus = 1.0 + (rel + 10.0) / 110.0
                if ttype == TREATY_HUMAN_DEV_COLLAB:
                    my_hdi = _development(ctx.country_row)
                    p_hdi = _development(ctx.partner_rows.get(partner, {}))
                    if p_hdi <= my_hdi:
                        continue
                    partner_bonus += p_hdi - my_hdi
                util = scores[goal] * partner_bonus * 0.5
                if util > best_util or (util == best_util and (best_partner == 0 or partner < best_partner)):
                    best_util = util
                    best_partner = partner
            if best_partner > 0:
                candidates.append(
                    DiplomaticCandidate(
                        goal=goal,
                        action_type="create_treaty",
                        treaty_id=0,
                        treaty_type=ttype,
                        target_country_id=best_partner,
                        utility=round(best_util, 6),
                        reason="propose_cooperation",
                    )
                )

    return candidates


def choose_diplomatic(options: Sequence[DiplomaticCandidate]) -> DiplomaticCandidate | None:
    """Deterministic selector breaking ties by action, treaty, and partner ID."""
    return min(
        options,
        key=lambda c: (-c.utility, c.action_type, c.treaty_id, c.treaty_type, c.target_country_id),
        default=None,
    )


@dataclass(frozen=True)
class DiplomaticPolicy:
    evaluator: Callable[[DiplomaticContext, DiplomaticProfile], Scores] = evaluate_diplomatic
    provider: Callable[[DiplomaticContext, DiplomaticProfile, Scores], Sequence[DiplomaticCandidate]] = provide_diplomatic
    selector: Callable[[Sequence[DiplomaticCandidate]], DiplomaticCandidate | None] = choose_diplomatic


DEFAULT_DIPLOMATIC_POLICY = DiplomaticPolicy()


def _cooldown_key(c: DiplomaticCandidate) -> str:
    if c.action_type == "create_treaty":
        return f"create:{c.treaty_type}:{c.target_country_id}"
    return f"{c.action_type}:{c.treaty_id}"


# Structured no-action diagnostics: every review pass records why the controller
# stayed silent, so long-term inactivity is measurable instead of inferred.
_DIAGNOSTIC_TOTAL_KEYS = (
    "reviews",
    "skipped_inactive_country",
    "skipped_budget_exhausted",
    "budget_refreshed",
    "no_choice",
    "choice_queued",
    "accepted",
    "rejected",
)
_BLOCKED_REASON_KEYS = {
    "cooldown": "blocked_cooldown",
    "inertia": "blocked_inertia",
    "restricted treaty category": "blocked_restricted_category",
    "fiscal safeguard": "blocked_fiscal_safeguard",
    "political safeguard": "blocked_political_safeguard",
}


def _diagnostics(state: GameState) -> dict[str, int]:
    diag = state.globals.get("sp2_diplomatic_review_diagnostics")
    if not isinstance(diag, dict):
        diag = {**{k: 0 for k in _DIAGNOSTIC_TOTAL_KEYS}, **{k: 0 for k in _BLOCKED_REASON_KEYS.values()}}
        state.globals["sp2_diplomatic_review_diagnostics"] = diag
    return diag


def decide_diplomatic(
    ctx: DiplomaticContext,
    profile: DiplomaticProfile,
    blocked: set[str],
    policy: DiplomaticPolicy = DEFAULT_DIPLOMATIC_POLICY,
) -> dict[str, Any]:
    """Evaluate diplomatic objectives, apply fiscal/political safeguards, and pick one action."""
    scores = dict(policy.evaluator(ctx, profile))
    row = ctx.country_row
    tax = float(row.get("budget_revenue_tax", 1.0) or 1.0)
    cash = float(row.get("available_money", 0.0) or 0.0)
    stability = float(row.get("gvt_stability", 1.0) or 1.0)
    fiscal_emergency = tax <= 0.0 or -cash > tax * profile.debt_limit
    political_emergency = stability < profile.min_stability

    eligible: list[DiplomaticCandidate] = []
    trace: list[dict[str, Any]] = []

    for c in policy.provider(ctx, profile, MappingProxyType(scores)):
        key = _cooldown_key(c)
        reason = ""
        if key in blocked:
            reason = "cooldown"
        elif not isfinite(c.utility) or (c.reason != "decline_invitation" and c.utility <= profile.inertia * 0.1):
            reason = "inertia"
        elif c.action_type == "create_treaty" and c.treaty_type not in profile.allowed_treaty_types:
            reason = "restricted treaty category"
        elif fiscal_emergency and c.action_type == "create_treaty" and c.goal != "economy":
            reason = "fiscal safeguard"
        elif political_emergency and c.action_type == "create_treaty":
            reason = "political safeguard"

        if not reason:
            eligible.append(c)
        trace.append({**asdict(c), "blocked": reason})

    selected = policy.selector(tuple(eligible))
    if selected is not None and selected not in eligible:
        raise ValueError("Selection outside guarded diplomatic candidates")

    return {
        "scores": scores,
        "candidates": trace,
        "choice": asdict(selected) if selected else None,
        "fiscal_emergency": fiscal_emergency,
        "political_emergency": political_emergency,
    }


def enable_diplomatic(
    state: GameState,
    player: str,
    country: int,
    profile: DiplomaticProfile,
    interval_days: int = 30,
) -> None:
    """Opt-in registration of a bounded diplomatic controller against an explicit grant."""
    if not isinstance(profile, DiplomaticProfile):
        raise TypeError("Expected a validated DiplomaticProfile")
    if type(interval_days) is not int or interval_days < 1:
        raise ValueError("Expected positive day interval")
    registry = state.globals.get("sp2_controllers", {})
    if any(
        e["config"]["country_id"] == country and "diplomatic_pilot" in e
        for e in registry.values()
    ):
        raise ValueError("Country already has a diplomatic controller")
    register_controller(
        state,
        Controller(
            player,
            country,
            "treaties",
            interval_days * DAY,
            state.time.total_minutes + interval_days * DAY,
        ),
    )
    profile_dict = asdict(profile)
    # Persist tuple fields as JSON-canonical lists so pre- and post-checkpoint
    # controller globals compare strictly equal after save/load round-trips.
    profile_dict["allowed_treaty_types"] = list(profile.allowed_treaty_types)
    state.globals["sp2_controllers"][player]["diplomatic_pilot"] = {
        "profile": profile_dict,
        "until": {},
        "actions": 0,
        "reviews": 0,
        "last_accepted_minute": None,
    }


def build_diplomatic_context(
    country_id: int,
    country_rows_by_id: Mapping[int, Row],
    relations_by_country: Mapping[int, dict[int, float]],
    treaty_rows: tuple[Row, ...],
    hostile_pairs: frozenset[tuple[int, int]],
    active_ids: tuple[int, ...],
    continents_by_country: Mapping[int, set[int]],
    geogroups_by_country: Mapping[int, set[int]],
) -> DiplomaticContext:
    rel_map = relations_by_country.get(country_id, {})
    overall = (sum(rel_map.values()) / len(rel_map)) if rel_map else 0.0
    return DiplomaticContext(
        country_id=country_id,
        country_row=country_rows_by_id[country_id],
        relations_by_partner=rel_map,
        overall_relation=overall,
        treaty_rows=treaty_rows,
        hostile_pairs=hostile_pairs,
        active_country_ids=active_ids,
        country_continents=frozenset(continents_by_country.get(country_id, ())),
        country_geogroups=frozenset(geogroups_by_country.get(country_id, ())),
        partner_rows=country_rows_by_id,
    )


def review_diplomatic(
    state: GameState,
    policy: DiplomaticPolicy = DEFAULT_DIPLOMATIC_POLICY,
) -> None:
    """Evaluate due diplomatic controllers and queue SP2DiplomaticAction intents."""
    registry = state.globals.get("sp2_controllers", {})
    now = state.time.total_minutes
    due_players: list[tuple[str, dict[str, Any], Controller]] = []
    for player, entry in sorted(registry.items()):
        if "diplomatic_pilot" not in entry:
            continue
        config = Controller(**entry["config"])
        if (
            now < config.next_minute
            or entry["pending"]
            or state.globals.get("sp2_controller_countries", {}).get(player) != config.country_id
        ):
            continue
        due_players.append((player, entry, config))
    if not due_players:
        return

    countries_df = state.tables.get("sp2_countries")
    if countries_df is None or countries_df.is_empty():
        return
    country_rows_by_id: dict[int, Row] = {
        int(r["id"]): r for r in countries_df.to_dicts()
    }
    active_ids = tuple(
        sorted(cid for cid, r in country_rows_by_id.items() if bool(r.get("activated", True)))
    )

    relations_by_country: dict[int, dict[int, float]] = {}
    rel_df = state.tables.get("sp2_relations")
    if rel_df is not None and not rel_df.is_empty():
        rel_sel = rel_df.select("country_a", "country_b", "relation")
        a_list = rel_sel["country_a"].to_list()
        b_list = rel_sel["country_b"].to_list()
        r_list = rel_sel["relation"].to_list()
        for a, b, r_val in zip(a_list, b_list, r_list, strict=True):
            a, b, r_val = int(a), int(b), float(r_val)
            relations_by_country.setdefault(a, {})[b] = r_val
            relations_by_country.setdefault(b, {})[a] = r_val

    treaties_df = state.tables.get("sp2_treaties")
    treaty_rows = tuple(treaties_df.to_dicts()) if treaties_df is not None and not treaties_df.is_empty() else ()
    # Bucket treaty rows by every country they involve (members, pending and
    # originals): provide_diplomatic only ever inspects rows touching its own
    # country, so the per-review scan collapses to its own bucket in table order.
    treaties_by_country: dict[int, list[Row]] = {}
    for row in treaty_rows:
        involved: set[int] = set()
        for key in (
            "side_a_active",
            "side_b_active",
            "side_a_pending",
            "side_b_pending",
            "side_a_originals",
            "side_b_originals",
        ):
            involved.update(int(x) for x in (row.get(key) or ()))
        for country in involved:
            treaties_by_country.setdefault(country, []).append(row)
    hostile_pairs = frozenset(active_war_pairs(state.tables.get("sp2_wars")))
    continents_by_country, geogroups_by_country = build_country_geo_index(
        state.tables.get("sp2_territories")
    )

    diag = _diagnostics(state)
    for player, entry, config in due_players:
        data = entry["diplomatic_pilot"]
        raw_profile = dict(data["profile"])
        if isinstance(raw_profile.get("allowed_treaty_types"), list):
            raw_profile["allowed_treaty_types"] = tuple(raw_profile["allowed_treaty_types"])
        profile = DiplomaticProfile(**raw_profile)
        cid = config.country_id
        if cid not in country_rows_by_id or not bool(country_rows_by_id[cid].get("activated", True)):
            diag["skipped_inactive_country"] += 1
            data["last_skip"] = {"minute": now, "reason": "inactive_country"}
            continue
        if data["actions"] >= profile.max_actions:
            # The action budget bounds activity bursts, not the controller's lifetime:
            # after one full idle cooldown window the controller returns to equilibrium
            # and becomes eligible for a fresh budget, so material changes are answered.
            last_accepted = data.get("last_accepted_minute")
            if last_accepted is not None and now - last_accepted < DAY * profile.cooldown_days:
                diag["skipped_budget_exhausted"] += 1
                data["last_skip"] = {"minute": now, "reason": "budget_exhausted"}
                continue
            data["actions"] = 0
            diag["budget_refreshed"] += 1

        ctx = build_diplomatic_context(
            cid,
            country_rows_by_id,
            relations_by_country,
            tuple(treaties_by_country.get(cid, ())),
            hostile_pairs,
            active_ids,
            continents_by_country,
            geogroups_by_country,
        )
        blocked = {k for k, v in data["until"].items() if v > now}
        trace = decide_diplomatic(ctx, profile, blocked, policy)
        data["reviews"] += 1
        diag["reviews"] += 1
        for cand in trace["candidates"]:
            if blocked_reason := cand.get("blocked"):
                key = _BLOCKED_REASON_KEYS.get(str(blocked_reason))
                if key is not None:
                    diag[key] += 1
        data["last_skip"] = {"minute": now, "reason": "" if trace["choice"] else "no_candidate"}
        if trace["choice"]:
            diag["choice_queued"] += 1
        else:
            diag["no_choice"] += 1
        data["last"] = {
            **trace,
            "minute": now,
            "country": cid,
            "result": None,
        }
        if choice := trace["choice"]:
            action = SP2DiplomaticAction(
                player_id=player,
                action_type=choice["action_type"],
                actor_country_id=cid,
                treaty_id=int(choice["treaty_id"]),
                treaty_type=int(choice["treaty_type"]),
                target_country_id=int(choice["target_country_id"]),
            )
            queue_command(state, action)


def feedback_diplomatic(state: GameState) -> None:
    """Record execution outcomes and update per-action cooldowns to prevent churn."""
    for result in state.globals.get("sp2_diplomatic_action_results", ()):
        entry = state.globals.get("sp2_controllers", {}).get(result["player_id"], {})
        data = entry.get("diplomatic_pilot")
        if not data or not (last := data.get("last")) or not last.get("choice"):
            continue
        if (
            last["minute"] != state.time.total_minutes
            or last["choice"]["action_type"] != result["action"]
            or result["actor_country_id"] != last["country"]
        ):
            continue
        last["result"] = dict(result)
        accepted = bool(result["accepted"])
        data["actions"] += int(accepted)
        if accepted:
            data["last_accepted_minute"] = last["minute"]
        diag = _diagnostics(state)
        diag["accepted" if accepted else "rejected"] += 1
        choice = last["choice"]
        key = (
            f"create:{choice['treaty_type']}:{choice['target_country_id']}"
            if choice["action_type"] == "create_treaty"
            else f"{choice['action_type']}:{choice['treaty_id']}"
        )
        data["until"][key] = last["minute"] + DAY * int(data["profile"]["cooldown_days"]) * (
            1 if accepted else 2
        )
