"""Compare local v7 snapshots without assuming simultaneous refresh of all caches."""

from collections import Counter
from math import fsum

import numpy as np
from sp2.funding import (
    EXPENSE_COLUMNS,
    RATIO_EXPENSE_COLUMNS,
    REVENUE_COLUMNS,
    program_cost,
)
from sp2.resource_demand import refresh_demand
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.treasury import DEBT_INTEREST_RATE
from world_endurance import world

from sp2_importer.discovery import discover_sp2_installation


def compare(countries, resources):
    assert countries["id"].equals(resources["id"])
    fields = [key + "_import_desired" for key in SP2_RESOURCE_PREFIXES]
    quantities = resources.select(fields).to_numpy()
    sums = np.add.accumulate(quantities, axis=1)[:, -1]
    current = refresh_demand(resources, countries)
    # A single independent resource isolates SDK IterateDemand's REAL32 inputs
    # and literals from changed populations and lagging national demand totals.
    population = countries["pop_political_control"].to_numpy().astype(np.float64)
    poverty = countries["pop_in_poverty"].to_numpy().astype(np.float32)
    development = countries["human_development"].to_numpy().astype(np.float32)
    fraction = ((np.float32(1) - poverty) * development).astype(np.float64)
    sdk = population * fraction * float(np.float32(498.2)) + population * 30
    sdk *= countries["demand_factor"].to_numpy()
    predicted = current["meat_import_desired"].to_numpy()
    relative = np.abs(predicted - sdk) / np.maximum(1, np.abs(predicted))
    result = Counter(
        countries=countries.height,
        matching_demand=int(
            np.sum(sums == countries["resource_demand_total"].to_numpy())
        ),
    )
    for row in countries.iter_rows(named=True):
        receipt = (
            row["gdp_value"] * row["human_development"] * row["personal_income_tax"] / 4
        )
        outlay = fsum(row[k] for k in EXPENSE_COLUMNS)
        outlay += fsum(program_cost(row, k) for k in RATIO_EXPENSE_COLUMNS)
        outlay += max(0, -row["available_money"]) * DEBT_INTEREST_RATE
        income = fsum(row[k] for k in REVENUE_COLUMNS)
        for key, value, recorded in (
            ("tax", receipt, row["budget_revenue_tax"]),
            ("expenses", outlay, row["budget_expenses"]),
            ("income", income, row["budget_revenues"]),
        ):
            if abs(value - recorded) <= max(1, abs(recorded)) * 1e-6:
                result[key] += 1
    return result, float(relative.max())


if __name__ == "__main__":
    total = Counter()
    maximum = 0.0
    folder = discover_sp2_installation().mod_dir / "save"
    for path in sorted(folder.glob("usa_day*.gss")):
        state = world(path)
        counts, gap = compare(
            state.tables["sp2_countries"].sort("id"),
            state.tables["sp2_country_resources"].sort("id"),
        )
        print(path.stem, counts, gap)
        total.update(counts)
        maximum = max(maximum, gap)
    assert total["countries"] > 0
    print("TOTAL", total, maximum)
