"""Authoritative SP2 internal-law edits, following SDK 1.5.7 GDataControlLayer."""

from dataclasses import dataclass

import polars as pl
from sp2.authority import authorized
from sp2.domestic import BORDER_FLAGS, DomesticAction, DomesticResult, execute_domestic
from sp2.party_policy import change_party_status
from sp2.political_news import publish_policy
from sp2.political_stability import PoliticalPolicyError, relative_stability
from sp2.transactions import atomic
from src.shared.actions import GameAction
from src.shared.state import GameState

# EInternalLaws order. Each row describes permitting a law: ideology shift,
# fertility factor, bilateral change and CalculateProbabilityOfAction preferences.
# Quarter steps encode the SDK double minus through double plus scale.
_RULES = {
    "freedom_of_speech": (-0.125, 1.0, 20, (4, 1, 1, 1)),
    "freedom_of_demonstration": (-0.10, 1.0, 20, (4, 1, 1, 0)),
    "women_suffrage": (-0.05, 1.0, 10, (3, 2, 0, 1)),
    "number_of_children": (-0.05, 2.0, 0, (2, 3, 3, 2)),
    "contraception": (-0.025, 0.5, 0, (3, 2, 1, 2)),
    "abortion": (-0.025, 0.75, 0, (3, 2, 1, 2)),
    "child_labor": (0.075, 1.0, 20, (1, 3, 3, 2)),
    "polygamy": (-0.025, 1.2, 0, (1, 2, 3, 2)),
    "same_sex_marriage": (-0.025, 1.0, 10, (3, 2, 0, 2)),
}
LAW_FIELDS = tuple(_RULES)
GROUP_STATUSES = ("legal", "illegal", "official")
_REQUIRED = (
    "internal_laws",
    "gvt_approval",
    "gvt_stability",
    "country_political_ideology",
    "birth_rate",
    "ai_individualism",
    "ai_hierarchical_distance",
    "ai_male_female",
)


@dataclass
class InternalLawsAction(GameAction):
    actor_country_id: int
    # (field, subject ID or zero, desired status). Never accept a client-supplied old value.
    changes: tuple[tuple[str, int, bool | str], ...]


def laws_available(row: dict) -> bool:
    return all(row.get(key) is not None for key in _REQUIRED) and len(
        row["internal_laws"]
    ) == len(LAW_FIELDS)


def group_status(row: dict, kind: str, key: int) -> str:
    for status in ("illegal", "official"):
        if key in (row.get(f"{status}_{kind}_ids") or ()):
            return status
    return "legal"


def _unit(value: float) -> float:
    return min(1.0, max(0.0, value))


def _approval(row, targets):
    ratings = (
        row["ai_individualism"],
        row["ai_hierarchical_distance"],
        row["ai_male_female"],
        1 - row["gvt_stability"],
    )
    scores = [
        _unit(4 * v / t if t > 2 else 4 * (1 - v) / (4 - t))
        for v, t in zip(ratings, targets, strict=True)
        if t != 2
    ]
    return sum(scores) / len(scores) - 0.5


def _law(row, others, shifts, field, value):
    index = LAW_FIELDS.index(field)
    flags = row["internal_laws"]
    ideology, births, relation, targets = _RULES[field]
    sign = 1 if value else -1
    approval = _approval(row, targets)
    if field == "number_of_children":
        approval = -approval
    row["gvt_approval"] = _unit(row["gvt_approval"] * (1 + sign * approval))
    row["country_political_ideology"] = _unit(
        row["country_political_ideology"] + sign * ideology
    )
    row["birth_rate"] *= births**sign
    flags[index] = value
    if field in row:
        row[field] = value
    if relation:
        for other in others:
            same = other.get(field, other["internal_laws"][index]) == value
            shifts[other["id"]].append(relation if same else -relation)


# Reactions of peers with the same group, indexed by their current status.
_REACTIONS = {
    ("legal", "illegal"): (-5, 5, -10),
    ("official", "illegal"): (-5, 5, -10),
    ("illegal", "legal"): (5, 0, 10),
    ("official", "legal"): (0, 0, -5),
    ("legal", "official"): (0, -5, 5),
    ("illegal", "official"): (0, -5, 5),
}


def _group(row, others, shifts, kind, key, old, status):
    ids = row.get(kind + "_ids") or []
    counts = row.get(kind + "_populations") or []
    if ids.count(key) != 1 or len(ids) != len(counts) or sum(counts) <= 0:
        return "Missing group or population"
    if any(row.get(f"{s}_{kind}_ids") is None for s in ("illegal", "official")):
        return "Group policies unavailable"
    if old == status:
        return None
    for tag in ("illegal", "official"):
        column = f"{tag}_{kind}_ids"
        members = set(row[column])
        members.discard(key)
        if status == tag:
            members.add(key)
        row[column] = sorted(members)
    if set(ids).issubset(row["illegal_" + kind + "_ids"]):
        return "At least one group must remain legal or official"
    share = counts[ids.index(key)] / sum(counts)
    approval = {"legal": 0.0, "illegal": -0.25, "official": 0.15}
    stability = {"legal": 0.0, "illegal": -0.30, "official": 0.20}
    row["gvt_approval"] = _unit(
        row["gvt_approval"] * (1 + share * (approval[status] - approval[old]))
    )
    # SDK ChangeLanguageStatus and ChangeReligionStatus only call
    # ChangeCountryStability for demotions, including official to illegal.
    if stability[status] < stability[old]:
        row["gvt_stability"] = relative_stability(row, share * (stability[status] - stability[old]))
    for other in others:
        if key in (other.get(kind + "_ids") or ()):
            index = GROUP_STATUSES.index(group_status(other, kind, key))
            shifts[other["id"]].append(_REACTIONS[old, status][index])
    return None


def _relations(state: GameState, actor: int, shifts: dict[int, list[int]]) -> bool:
    affected = [country for country, deltas in shifts.items() if deltas]
    if not affected:
        return True
    pairs = state.tables["sp2_relations"]
    if not pairs.schema["relation"].is_float() or not all(
        pairs.schema[column].is_integer() for column in ("country_a", "country_b")
    ):
        return False
    a, b = pl.col("country_a"), pl.col("country_b")
    peer = pl.when(a == actor).then(b).when(b == actor).then(a)
    touched = (
        pairs.select("relation", peer=peer).with_row_index()
        .filter(pl.col("peer").is_in(affected))
    )
    if (
        touched.height != len(affected) or touched["peer"].n_unique() != len(affected)
        or not touched["relation"].is_between(-100, 100).fill_null(False).all()
    ):
        return False
    # Only affected peers cross into Python. Clamp each step in SDK order.
    values = []
    for _, value, country in touched.iter_rows():
        for delta in shifts[country]:
            value = max(-100.0, min(100.0, value + delta))
        values.append(value)
    column = pairs["relation"].clone().scatter(touched["index"], values)
    state.update_table("sp2_relations", pairs.with_columns(column))
    return True


def _priority(change):
    field, key, value = change
    # Legalize before banning so an atomic swap cannot transiently outlaw all groups.
    if field in ("language", "religion"):
        return (0 if field == "language" else 1, value == "illegal", key)
    return (2, value, key) if field == "party_banned" else (3, 0, LAW_FIELDS.index(field))


def _valid(changes):
    if type(changes) is not tuple or not 1 <= len(changes) <= 512:
        return False
    seen = set()
    for entry in changes:
        if type(entry) is not tuple or len(entry) != 3:
            return False
        field, key, value = entry
        if (
            type(field) is not str
            or type(key) is not int
            or not 0 <= key < 2**31
            or (field, key) in seen
        ):
            return False
        seen.add((field, key))
        if field in ("language", "religion"):
            if not key or type(value) is not str or value not in GROUP_STATUSES:
                return False
        elif type(value) is not bool or (
            field != "party_banned" and (key != 0 or field not in (*LAW_FIELDS, *BORDER_FLAGS))
        ):
            return False
    return True


@atomic
def execute_laws(state: GameState, action: InternalLawsAction) -> DomesticResult:
    actor = action.actor_country_id
    if not authorized(state, action.player_id, actor) or not _valid(action.changes):
        return DomesticResult(False, "Invalid internal policy request")
    # SDK sp2_politic_event_handler.cpp:168–198 processes both borders
    # before group policies and laws. Later edits must see their effects.
    borders = {
        field: value for field, _, value in action.changes
        if field in BORDER_FLAGS and isinstance(value, bool)
    }
    border_changed = False
    for field in BORDER_FLAGS:
        if field in borders:
            result = execute_domestic(state, DomesticAction(action.player_id, actor, field, borders[field]))
            if not result.accepted:
                return result
            border_changed |= result.reason != "Unchanged"
    frame = state.tables["sp2_countries"]
    relations = state.tables.get("sp2_relations")
    if relations is None or not {"country_a", "country_b", "relation"} <= set(
        relations.columns
    ):
        return DomesticResult(False, "Relations unavailable")
    row = frame.filter(pl.col("id") == actor).row(0, named=True)
    if not laws_available(row) or not row.get("activated", True):
        return DomesticResult(False, "Country law data unavailable")
    if len(borders) == len(action.changes):
        return DomesticResult(True, "Border policy applied" if border_changed else "Unchanged")
    peers = frame.select(
        "id",
        "internal_laws",
        *(k for k in ("activated", *LAW_FIELDS) if k in frame),
        *(
            k
            for k in frame.columns
            if k.endswith(("_language_ids", "_religion_ids"))
            or k in ("language_ids", "religion_ids")
        ),
    )
    others = [
        r
        for r in peers.iter_rows(named=True)
        if r["id"] != actor and r.get("activated", True)
    ]
    if any(len(r["internal_laws"] or ()) != len(LAW_FIELDS) for r in others):
        return DomesticResult(False, "Incomplete peer policies")
    shifts: dict[int, list[int]] = {r["id"]: [] for r in others}
    remaining = (change for change in action.changes if change[0] not in BORDER_FLAGS)
    changed = border_changed
    for field, key, value in sorted(remaining, key=_priority):
        try:
            if field == "party_banned":
                changed |= change_party_status(state, row, key, bool(value))
                continue
            if field in ("language", "religion"):
                old = group_status(row, field, key)
                reason = _group(row, others, shifts, field, key, old, value)
                if reason:
                    return DomesticResult(False, reason)
            else:
                old = row.get(field, row["internal_laws"][LAW_FIELDS.index(field)])
                if type(old) is not bool:
                    return DomesticResult(False, "Invalid law status")
                if old != value:
                    _law(row, others, shifts, field, value)
        except PoliticalPolicyError as exc:
            return DomesticResult(False, str(exc))
        if old != value:
            publish_policy(state, row, field, key, old, value)
            changed = True
    if not changed:
        return DomesticResult(True, "Unchanged")
    if not _relations(state, actor, shifts):
        return DomesticResult(False, "Incomplete policy relations")
    before = frame.filter(pl.col("id") == actor).row(0, named=True)
    changes = [
        pl.when(pl.col("id") == actor)
        .then(pl.lit(v, dtype=frame.schema[k]))
        .otherwise(pl.col(k))
        .alias(k)
        for k, v in row.items()
        if v != before[k]
    ]
    if changes:
        state.update_table("sp2_countries", frame.with_columns(changes))
    if all(field == "party_banned" for field, _, _ in action.changes):
        return DomesticResult(True, "Party status applied")
    return DomesticResult(True, "Internal policies applied")
