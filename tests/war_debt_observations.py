"""Reconcile daily campaign observations with settlement and peace decisions."""

from collections import Counter, defaultdict
from math import fsum, isclose

from sp2.treasury import DEBT_INTEREST_RATE


def debt_flows(rows):
    """Separate primary flows, debt interest and changes outside budget settlement."""
    initial = rows[0]["cash"]
    current = initial.copy()
    primary, interest, other = Counter(), Counter(), Counter()
    cycles = Counter()
    exits = Counter()
    failures = []
    recent = defaultdict(list)
    for day, row in enumerate(rows):
        if row["day"] != day or row["cash"].keys() != initial.keys():
            raise ValueError("Incomplete daily history")
        failures.extend(row["bankruptcies"])
        for entry in row["settled"]:
            key = str(entry["country_id"])
            before, after = entry["before"], entry["after"]
            if not row["minute"] - 1440 < entry["commit_minute"] <= row["minute"]:
                raise ValueError("Stale settlement")
            other[key] += before - current[key]
            due = max(0.0, -before) * DEBT_INTEREST_RATE * (entry["elapsed_days"] / 365)
            primary[key] += after - before + due
            interest[key] += due
            recent[key].append(after - before)
            cycles[key] += 1
            if before < 0 <= after:
                exits[key] += 1
            current[key] = after
        for key, closing in row["cash"].items():
            other[key] += closing - current[key]
            current[key] = closing

    for key, balance in current.items():
        predicted = initial[key] + primary[key] - interest[key] + other[key]
        if not isclose(balance, predicted, abs_tol=0.01, rel_tol=1e-12):
            raise ValueError("Unreconciled treasury")
    debtors = {cid for cid, value in current.items() if value < 0}
    opening = {cid for cid, value in initial.items() if value < 0}
    both = opening & debtors
    return {
        "cycles_per_country": dict(Counter(cycles.values())),
        "opening": len(opening),
        "closing": len(debtors),
        "cleared_from_opening": len(opening - debtors),
        "new_since_opening": len(debtors - opening),
        "reduced_but_owing": sum(current[cid] > initial[cid] for cid in both),
        "deeper_in_debt": sum(current[cid] < initial[cid] for cid in both),
        "exited_at_settlement": len(exits),
        "relapsed_by_end": len(exits.keys() & debtors),
        "primary_negative": sum(primary[cid] < 0 for cid in debtors),
        "interest_absorbs_surplus": sum(
            0 <= primary[cid] < interest[cid] for cid in debtors
        ),
        "positive_after_interest": sum(
            primary[cid] >= interest[cid] for cid in debtors
        ),
        "covered_if_interest_refunded": sum(
            current[cid] + interest[cid] >= 0 for cid in debtors
        ),
        "eight_net_gains": sum(
            len(recent[cid]) >= 8 and min(recent[cid][-8:]) > 0 for cid in debtors
        ),
        "eight_net_losses": sum(
            len(recent[cid]) >= 8 and max(recent[cid][-8:]) < 0 for cid in debtors
        ),
        "bankruptcies": failures,
        "debt_open": -fsum(initial[cid] for cid in opening),
        "debt_close": -fsum(current[cid] for cid in debtors),
        "primary": fsum(primary.values()),
        "interest": fsum(interest.values()),
        "other": fsum(other.values()),
        "nonbudget_countries": sum(abs(v) > 0.01 for v in other.values()),
    }


def peace_reviews(rows):
    wars, ends = {}, {}
    reviews = defaultdict(list)
    for row in rows:
        for war in row["wars"]:
            ident = war["war_id"]
            wars.setdefault(ident, war)
            if not war["is_active"]:
                ends.setdefault(ident, row["day"])
        for item in row["reviews"]:
            reviews[item["war"]].append((row["day"], item))
    result = []
    for ident, war in wars.items():
        checks = reviews[ident]
        first_day, first = checks[0] if checks else (None, None)
        result.append(
            {
                "war": ident,
                "attacker": war["master_attacking"],
                "defender": war["master_defending"],
                "start": (war["declared_minute"] - rows[0]["minute"]) / 1440,
                "end": ends.get(ident),
                "checks": len(checks),
                "first": first,
                "eligible_age": (first["minute"] - war["declared_minute"]) / 1440
                if first
                else None,
                "settled_on_first": first_day is not None
                and first_day == ends.get(ident),
            }
        )
    return result
