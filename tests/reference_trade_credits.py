"""Replay the local order books with fixed ranks, access, capacities and taxes.

This compares two ways of clearing an order at one observation. The
snapshots lack the exact opening capacity, ranks and per-supplier fills.
"""

from pathlib import Path
from unittest.mock import patch

from sp2.systems import sp2_market_system as market
from src.shared.state import GameState
from world_endurance import world

from sp2_importer.discovery import discover_sp2_installation


def _replay(observed: GameState, *, revalue: bool) -> tuple[float, ...]:
    resources = observed.tables["sp2_country_resources"]
    countries = observed.tables["sp2_countries"]
    state = GameState(tables=observed.tables.copy())
    state.globals["sp2_global_cycles_elapsed_days"] = [16.0]
    original_orders = market._orders
    original_clear = market._ResourceOrders.clear

    def fixed_orders(ledger, country_table):
        books = original_orders(ledger, country_table)
        for book in books:
            book.supply = resources[book.prefix + "_export_order"].to_list()
            book.demand = resources[book.prefix + "_import_order"].to_list()
        return books

    def gross_only(book, ranked, capacity, excluded):
        # Preserve real tax rates when the treasury posts the matched flows.
        rates, factors = book.rates, book.revaluation
        book.rates = [0.0] * len(rates)
        book.revaluation = [1.0] * len(factors)
        try:
            original_clear(book, ranked, capacity, excluded)
        finally:
            book.rates, book.revaluation = rates, factors

    clear = original_clear if revalue else gross_only
    with patch.object(market, "_orders", fixed_orders), patch.object(market._ResourceOrders, "clear", clear):
        market.SP2MarketSystem().update(state, 0.0)

    result = state.tables["sp2_country_resources"]
    after = state.tables["sp2_countries"]
    if not resources["id"].equals(result["id"]) or not countries["id"].equals(after["id"]):
        raise ValueError("Observation and replay country orders differ")
    bought = sold = import_error = export_error = 0.0
    for prefix in market.SP2_RESOURCE_PREFIXES:
        incoming, outgoing = prefix + "_import", prefix + "_export"
        bought += result[incoming].sum()
        sold += result[outgoing].sum()
        import_error += (result[incoming] - resources[incoming]).abs().sum()
        export_error += (result[outgoing] - resources[outgoing]).abs().sum()
        if abs(result[incoming + "_gross"].sum() - result[outgoing].sum()) > 0.01:
            raise ValueError("Unbalanced commodity deliveries")
    taxes = (after["budget_revenue_exports"] - countries["budget_revenue_exports"]).abs().sum()
    return bought, sold, import_error, export_error, taxes


def compare(path: Path) -> tuple[float, tuple[float, ...], tuple[float, ...]]:
    game = world(path)
    return game.globals["sp2_relation_epoch"], _replay(game, revalue=False), _replay(game, revalue=True)


if __name__ == "__main__":
    folder = discover_sp2_installation().mod_dir / "save"
    observations = sorted(compare(path) for path in folder.glob("usa_day*.gss"))
    if not observations:
        raise FileNotFoundError("No local usa_day captures")
    print("day method imports exports absolute_import_error absolute_export_error absolute_trade_receipt_error (billions)")
    for day, previous, updated in observations:
        for label, metrics in (("gross", previous), ("credit", updated)):
            print(round(day, 3), label, *(round(value / 1e9, 3) for value in metrics))
