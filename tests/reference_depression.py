"""Test a regional event hypothesis against the two installed cash snapshots."""

from sp2.economic_events import economic_partners
from sp2.systems.sp2_random_events import apply_economic_random_event
from world_endurance import world

from sp2_importer.discovery import discover_sp2_installation

# The independent regional replay identified the 4% production loss here.
TARGET = 114


def _cash(state):
    return state.tables["sp2_countries"].select("id", "available_money").sort("id")


def compare() -> None:
    folder = discover_sp2_installation().mod_dir / "save"
    opening, closing = (world(folder / f"usa_day_{day}.gss") for day in (20, 30))
    clock = opening.globals["sp2_import_cursor"]["last_budget_iteration_days"]
    assert closing.globals["sp2_import_cursor"]["last_budget_iteration_days"] == clock
    before, after = _cash(opening), _cash(closing)
    assert before["id"].equals(after["id"]) and before["id"].n_unique() == before.height == 194
    observed = before["available_money"] - after["available_money"]
    print("OBSERVED", clock, "debits", (observed > 0).sum(), "total", observed.sum())
    for state, original in ((opening, before), (closing, after)):
        # Only these throwaway copies receive the event. The two endpoint
        # estimates remain separate because the exact event time is unknown.
        partners = economic_partners(state.tables["sp2_treaties"], TARGET)
        apply_economic_random_event(state, "economic_depression", TARGET, partners)
        predicted = original["available_money"] - _cash(state)["available_money"]
        error = (observed - predicted).abs()
        assert error.is_finite().all() and error.null_count() == 0
        print(
            "ESTIMATE", state.time.total_minutes, "partners", len(partners),
            "same debit set", (observed > 0).equals(predicted > 0),
            "total", predicted.sum(), "absolute error", error.sum(),
            "within cent", (error < 0.01).sum(),
        )
        for country in (TARGET, 184):
            mask = original["id"] == country
            print("COUNTRY", country, "observed", observed.filter(mask).item(),
                  "predicted", predicted.filter(mask).item())


if __name__ == "__main__":
    compare()
