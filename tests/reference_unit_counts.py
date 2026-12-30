"""Compare both interpretations of the unit word against saved annual upkeep."""

from math import isclose
from pathlib import Path

from sp2.systems.sp2_military import compute_country_military_upkeep
from test_sp2_differential_comparison import decode_snapshot_records

from sp2_importer import military_save_decoder as military
from sp2_importer.combat_data_parser import parse_unit_type_definitions
from sp2_importer.discovery import discover_sp2_installation
from sp2_importer.parsers import parse_common_config
from sp2_importer.save_importer import parse_server_save_block


def compare(path: Path, definitions: list[dict], infantry: float) -> None:
    raw = path.read_bytes()
    header = parse_server_save_block(raw)
    designs, end, count = military.parse_unit_designs_semantic(
        raw, 181, header.dal_unit_design_count
    )
    groups, units, _, _ = military.parse_unit_groups_and_units_semantic(
        raw, end + 4, count
    )
    day, _, countries, _ = decode_snapshot_records(path)
    rows = military.units_to_polars(units, designs, definitions)
    prices = military.unit_designs_to_polars(designs, infantry_value=infantry)
    status = {g.group_id: g.status for g in groups}
    costs = dict(prices.select("design_id", "cost").iter_rows())
    hdi = {c.country_id: c.human_development for c in countries if c.activated}
    governments = {c.country_id: c.gvt_type for c in countries if c.activated}
    known = {
        c.country_id: c.budget_expense_unit_upkeep
        for c in countries
        if c.activated and c.budget_expense_unit_upkeep > 0
    }
    full = {d["id"]: d["hp"] for d in definitions}
    health = {d.design_id: full[d.display_type_id] for d in designs}
    partial = sum(u.hp % health[u.design_id] != 0 for u in units)
    print(
        f"day {day:.3f} records {rows.height} partial {partial} measured {len(known)}"
    )
    for field in ("hp", "qty"):
        records = [
            (owner, status[gid], design, quantity, training)
            for owner, gid, design, quantity, training in rows.select(
                "owner_id", "group_id", "design_id", field, "training"
            ).iter_rows()
        ]
        estimates = compute_country_military_upkeep(records, costs, hdi, governments)
        matches = sum(isclose(estimates[i], v, rel_tol=1e-5) for i, v in known.items())
        close = sum(isclose(estimates[i], v, rel_tol=0.01) for i, v in known.items())
        print(
            field,
            rows[field].sum(),
            "matches",
            matches,
            "within 1%",
            close,
            "country 2",
            estimates.get(2),
            "saved",
            known.get(2),
        )


if __name__ == "__main__":
    root = discover_sp2_installation().mod_dir
    definitions = parse_unit_type_definitions(
        root / "data/military/unit_types.xml", strict=True
    )
    common = parse_common_config(
        root / "data/config/common.xml", strict_production=True
    )
    for path in sorted((root / "save").glob("usa_day*.gss")):
        compare(path, definitions, common["scalars"]["infantry_value"])
