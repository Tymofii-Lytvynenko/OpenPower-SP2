"""Summarize daily snapshots without counting retained notices every day."""

import json
from collections import Counter
from itertools import pairwise

from sp2.systems.sp2_diplomacy import EMBARGO_TYPES


def summarize(path, player=184):
    with path.open(encoding="utf-8") as stream:
        return observations((json.loads(line) for line in stream), player)


def observations(rows, player):
    wars = {}
    starts = {}
    settlements = {}
    proposals = {}
    events = {}
    control = set()
    offers = {}
    sanctions = {}
    pairs = set()
    prior_debt = set()
    recovered = set()
    ever_negative = set()
    involvement = set()
    conflict_days = 0
    active = set()
    opening = set()
    days = 0
    fiscal = {}
    elections = 0
    for day, entry in enumerate(rows):
        if entry["day"] != day:
            raise ValueError("Missing or duplicate day")
        days = day
        debt = set(entry.get("negative_cash", ()))
        ever_negative.update(debt)
        recovered.update(prior_debt - debt)
        prior_debt = debt
        fiscal = entry["fiscal"]
        elections = entry["elections"]
        if day == 0:
            opening = {t["treaty_id"] for t in entry["treaties"]}
        if "treaties" in entry:
            pairs = {
                (t["treaty_type"], issuer, target)
                for t in entry["treaties"]
                if t["treaty_type"] in EMBARGO_TYPES and t["is_active"]
                for issuer in t["side_a_active"]
                for target in t["side_b_active"]
            }
        for treaty in entry.get("treaties", ()):
            ident = treaty["treaty_id"]
            kind = treaty["treaty_type"]
            if ident not in opening:
                proposals[ident] = kind
                if (
                    kind in EMBARGO_TYPES
                    and treaty["is_active"]
                    and player in treaty["side_b_active"]
                ):
                    sanctions.setdefault(ident, day)
        for ident in entry["pending"]:
            offers.setdefault(ident, day)
        if "wars" in entry:
            active.clear()
            for war in entry["wars"]:
                ident = war["war_id"]
                wars[ident] = war
                starts.setdefault(ident, day)
                if not war["is_active"]:
                    settlements.setdefault(ident, day)
                if war["is_active"]:
                    active.add(ident)
                if player in war["attacking_side"] or player in war["defending_side"]:
                    involvement.add(ident)
        if day and active:
            conflict_days += 1
        for event in entry.get("economic", ()):
            key = event["hour"], event["region"], event["event"]
            events[key] = event
        for change in entry.get("control", ()):
            control.add(change["sequence"])
    arrivals = sorted(set(offers.values()) - {0})
    stops = [0, *arrivals, days + 1]
    caps = Counter((kind, issuer) for kind, issuer, _ in pairs if issuer != player)
    principals = Counter(
        tuple(sorted((war["master_attacking"], war["master_defending"])))
        for war in wars.values()
        if "master_attacking" in war and "master_defending" in war
    )
    return {
        "negative_cash_final": len(prior_debt),
        "negative_cash_ever": len(ever_negative),
        "returned_to_nonnegative": len(recovered),
        "still_nonnegative": len(recovered - prior_debt),
        "repeat_wars": sum(count - 1 for count in principals.values()),
        "foreign_at_both_caps": sum(
            all(caps[kind, issuer] >= 2 for kind in EMBARGO_TYPES)
            for issuer in {issuer for _, issuer in caps}
        ),
        "days": days,
        "fiscal": fiscal,
        "elections": elections,
        "new_treaty_ids_by_type": dict(Counter(proposals.values())),
        "invitation_days": offers,
        "longest_gap_without_new_invitation": max(
            b - a - 1 for a, b in pairwise(stops)
        ),
        "embargo_days": sanctions,
        "active_embargo_pairs_by_type": dict(Counter(kind for kind, _, _ in pairs)),
        "wars": len(wars),
        "settled": sum(not w["is_active"] for w in wars.values()),
        "settled_duration_days": dict(
            Counter(end - starts[ident] for ident, end in settlements.items())
        ),
        "player_wars": sorted(involvement),
        "conflict_days": conflict_days,
        "control_changes": len(control),
        "events": dict(Counter(e["event"] for e in events.values())),
        "affected_countries": len({e["country"] for e in events.values()}),
        "player_events": dict(
            Counter(e["event"] for e in events.values() if e["country"] == player)
        ),
    }
