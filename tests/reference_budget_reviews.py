"""Opt-in comparison of ranked decisions with adjacent local v7 observations.

Run from the SP2 root with the engine, module and tests on PYTHONPATH.
The captured country is 184. These endpoints do not identify the decision
minute or actor. This probe never advances the campaign.
"""

from collections import Counter
from itertools import pairwise
from pathlib import Path

from sp2.budget_review import plan_programs, rank_programs
from sp2.domestic import RATIO_EXPENSE_COLUMNS
from sp2.pilot import ledger
from sp2.regional_economy import exposed_tourism
from world_endurance import world

from sp2_importer.discovery import discover_sp2_installation

EPS = 1e-6
Row = dict[str, float]


def _capture(path: Path) -> tuple[float, dict[int, Row]]:
    game = world(path)
    if game.globals["reference_wars"]:
        raise ValueError("This comparison needs peacetime endpoints")
    rows = {}
    tourism = exposed_tourism(game.tables["sp2_territories"])
    for row in game.tables["sp2_countries"].iter_rows(named=True):
        if row["activated"] and row["id"] != 184:
            row["tourism_funding_basis"] = tourism.get(row["id"], 0.0)
            rows[row["id"]] = row
    return game.globals["sp2_relation_epoch"], rows


def _compatible(before: Row, after: Row, sign: int) -> bool:
    # Each program can use a particular rank at most once. Saturated lines
    # can consume a rank without moving, so consider all compatible prefixes.
    first = 0.05 if sign > 0 else 0.10
    reachable = {0}
    for key in RATIO_EXPENSE_COLUMNS:
        old, new = before[key], after[key]
        following = set(reachable) if abs(new - old) < EPS else set()
        for rank in range(10):
            candidate = min(1.0, max(0.0, old + sign * (first - 0.005 * rank)))
            if abs(candidate - new) < EPS:
                bit = 1 << rank
                following.update(mask | bit for mask in reachable if not mask & bit)
        if not following:
            return False
        reachable = following
    return any((1 << n) - 1 in reachable for n in range(1, 11))


def _rank_match(before: Row, after: Row, ratings: Row, sign: int) -> bool:
    stopped = False
    order = rank_programs(ratings, increase=sign > 0, at_war=False)
    for rank, key in enumerate(order):
        amount = (0.05 if sign > 0 else 0.10) - 0.005 * rank
        projection = min(1.0, max(0.0, before[key] + sign * amount))
        if not stopped and abs(projection - after[key]) < EPS:
            continue
        if abs(before[key] - after[key]) >= EPS:
            return False
        stopped = True
    return True


def compare(folder: Path) -> Counter[str]:
    captures = sorted(
        (_capture(path) for path in folder.glob("usa_day*.gss")),
        key=lambda item: item[0],
    )
    if len(captures) < 2:
        raise ValueError("At least two synchronized captures required")
    counts: Counter[str] = Counter()
    for (start, a), (end, b) in pairwise(captures):
        if start >= end or a.keys() != b.keys():
            raise ValueError("Expected increasing dates and matching country IDs")
        for country, before in a.items():
            after = b[country]
            counts["intervals"] += 1
            changed = sum(
                abs(before[k] - after[k]) >= EPS for k in RATIO_EXPENSE_COLUMNS
            )
            if not changed:
                continue
            counts["changed"] += 1
            counts["at_least_eight"] += int(changed >= 8)
            plan = plan_programs(before, ledger(before), set(), False, 0.05)
            projected = before | dict(plan.changes)
            counts["complete_plan_match"] += int(
                all(abs(projected[k] - after[k]) < EPS for k in RATIO_EXPENSE_COLUMNS)
            )
            if all(
                abs(0.5 * before[k] - after[k]) < EPS for k in RATIO_EXPENSE_COLUMNS
            ):
                counts["halved"] += 1
                continue
            sign = 1 if _compatible(before, after, 1) else -1
            if sign < 0 and not _compatible(before, after, -1):
                counts["other"] += 1
                continue
            counts["raises" if sign > 0 else "cuts"] += 1
            opening = _rank_match(before, after, before, sign)
            closing = _rank_match(before, after, after, sign)
            counts["opening_rank"] += int(opening)
            counts["closing_rank"] += int(closing)
            counts["either_rank"] += int(opening or closing)
    return counts


if __name__ == "__main__":
    print(dict(compare(discover_sp2_installation().mod_dir / "save")))
