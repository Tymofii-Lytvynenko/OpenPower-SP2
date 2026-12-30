"""Population groups for political holdings, SDK sp2_world_behavior.cpp:310–565."""

from collections import Counter
from collections.abc import Iterable, Sequence
from struct import Struct
from typing import cast

import numpy as np
import polars as pl

GROUPS = ("religion", "language")
GROUP_FIELDS = tuple(
    f"{group}_{suffix}" for group in GROUPS for suffix in ("ids", "populations")
)
_COHORTS = ("population_15", "population_15_65", "population_65")
_FLOAT32_STRUCT = Struct("<f")


def _r32(value: float) -> float:
    return cast(float, _FLOAT32_STRUCT.unpack(_FLOAT32_STRUCT.pack(value))[0])


def _build_list_series_fast(
    name: str, lists: Sequence[object], dtype: pl.DataType
) -> pl.Series:
    """Build a List(Int64) Series via one flat NumPy buffer + Rust group_by (4x faster)."""
    n = len(lists)
    if n == 0:
        return pl.Series(name, [], dtype=dtype)
    if isinstance(dtype, pl.List) and dtype.inner == pl.Int64:
        int_lists = cast(Sequence[list[int]], lists)
        lens = [len(sub) for sub in int_lists]
        if all(length > 0 for length in lens):
            flat = np.fromiter(
                (v for sub in int_lists for v in sub),
                dtype=np.int64,
                count=sum(lens),
            )
            rids = np.repeat(np.arange(n, dtype=np.int32), lens)
            grouped = (
                pl.DataFrame({"_r": rids, "_v": flat})
                .group_by("_r", maintain_order=True)
                .agg(pl.col("_v"))["_v"]
            )
            return grouped.cast(dtype).alias(name)
    return pl.Series(name, lists, dtype=dtype)


def _apply_remainder(
    result: dict[int, int], local: dict[int, int], population: int, largest: int
) -> None:
    # Rounding and groups absent locally leave a remainder for the largest
    # group. A sharp loss can exceed its size, so cap each debit at zero.
    remainder = population - sum(result.values())
    if remainder >= 0:
        result[largest] += remainder
        return
    for key in sorted(local, key=local.__getitem__, reverse=True):
        debit = min(result[key], -remainder)
        result[key] -= debit
        remainder += debit
        if not remainder:
            break


def _apply_conversions(
    result: dict[int, int], illegal: set[int], years: float, conversion: float
) -> None:
    if not illegal or years <= 0:
        return
    legal = [key for key in result if key not in illegal]
    if not legal:
        return
    target = max(legal, key=result.__getitem__)
    rate = _r32(years * conversion)
    for key, count in result.items():
        if key in illegal:
            amount = min(count, int(_r32(rate * count)))
            result[key] -= amount
            result[target] += amount


def distribution(
    local: dict[int, int],
    national: dict[int, int],
    illegal: set[int],
    *,
    population: int,
    arriving: int,
    leaving: int,
    years: float,
    conversion: float,
) -> dict[int, int]:
    """Reconcile both classifications to the same observed cohort total."""
    if not local:
        if not population or not national:
            return {}
        local = {max(national, key=national.__getitem__): 0}
    if len(local) == 1:
        return {next(iter(local)): population}
    largest = max(local, key=local.__getitem__)
    total = sum(national.values())
    natural = population - sum(local.values()) - arriving + leaving
    outgoing = leaving
    result: dict[int, int] = {}
    for key, count in local.items():
        share = _r32(national.get(key, 0) / total) if total else 0.0
        new = max(0, count + int(_r32(share * natural)))
        if key not in illegal:
            new += int(_r32(share * arriving))
        emigrants = int(_r32(share * leaving)) * (10 if key in illegal else 1)
        departed = min(new, outgoing, emigrants)
        result[key] = new - departed
        outgoing -= departed
    _apply_remainder(result, local, population, largest)
    _apply_conversions(result, illegal, years, conversion)
    return result


def _apply_group_patch(
    frame: pl.DataFrame, columns: dict[str, list[object]]
) -> pl.DataFrame:
    if not columns["id"]:
        return frame
    fields = frame.schema
    # Fast path when `frame` is ALREADY the exact due subset in matching row order.
    if len(columns["id"]) == frame.height and frame["id"].to_list() == columns["id"]:
        return frame.with_columns(
            [
                _build_list_series_fast(key, vals, fields[key])
                for key, vals in columns.items()
                if key != "id"
            ]
        )
    series_map = {
        key: (
            pl.Series(key, vals, dtype=fields[key])
            if key == "id"
            else _build_list_series_fast(key, vals, fields[key])
        )
        for key, vals in columns.items()
    }
    return frame.update(pl.DataFrame(series_map), on="id")


def _filter_unchanged_id_cols(
    columns: dict[str, list[object]], ids_changed: dict[str, bool]
) -> dict[str, list[object]]:
    return {
        k: v
        for k, v in columns.items()
        if k == "id"
        or k.endswith("_populations")
        or ids_changed[k.removesuffix("_ids")]
    }


def _collect_country_group_patch(
    totals: dict[int, dict[str, Counter[int]]],
    profiles: dict[int, dict[str, tuple[dict[int, int], set[int]]]],
) -> dict[str, list[object]]:
    country_cols: dict[str, list[object]] = {key: [] for key in ("id", *GROUP_FIELDS)}
    c_ids_changed: dict[str, bool] = dict.fromkeys(GROUPS, False)
    for cid, groups in totals.items():
        country_cols["id"].append(cid)
        for group, counts in groups.items():
            # Preserve the imported order for tied scores and stable checkpoints.
            weights, _ = profiles[cid][group]
            keys = [key for key in weights if key in counts] + sorted(
                counts.keys() - weights.keys()
            )
            if not c_ids_changed[group] and keys != list(weights):
                c_ids_changed[group] = True
            country_cols[group + "_ids"].append(keys)
            country_cols[group + "_populations"].append([counts[key] for key in keys])
    return _filter_unchanged_id_cols(country_cols, c_ids_changed)


def update_groups(
    countries: pl.DataFrame,
    regions: pl.DataFrame,
    scheduled: Iterable[int],
    *,
    migration: bool = False,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Use the previous national shares for every region in the same callback."""
    if not set(GROUP_FIELDS) <= set(countries.columns) or not {
        "id",
        *GROUP_FIELDS,
    } <= set(regions.columns):
        return countries, regions
    ids = sorted(set(scheduled))
    restrictions = [
        f"illegal_{group}_ids"
        for group in GROUPS
        if f"illegal_{group}_ids" in countries
    ]
    national = countries.select("id", *GROUP_FIELDS, *restrictions).filter(
        pl.col("id").is_in(ids)
    )
    profiles: dict[int, dict[str, tuple[dict[int, int], set[int]]]] = {}
    for row in national.iter_rows(named=True):
        profiles[cast(int, row["id"])] = {
            group: (
                dict(
                    zip(
                        cast(list[int], row[group + "_ids"]),
                        cast(list[int], row[group + "_populations"]),
                        strict=True,
                    )
                ),
                set(cast(list[int], row.get("illegal_" + group + "_ids") or ())),
            )
            for group in GROUPS
        }
    id_set = set(ids)
    region_cids = cast(list[int], regions["country_id"].to_list())
    subset = (
        regions
        if regions.height <= len(ids) * 40 and set(region_cids) <= id_set
        else regions.filter(pl.col("country_id").is_in(ids))
    )
    if subset.is_empty():
        return countries, regions
    arrivals, departures, frequency = pl.lit(0), pl.lit(0), pl.lit(0.0)
    if migration:
        frequency = pl.col("_freq")
        cohorts = ("_post15", "_post1565", "_post65")
        arrivals = pl.sum_horizontal(
            (pl.col(k) * pl.col("_immig") * frequency).floor() for k in cohorts
        )
        departures = pl.sum_horizontal(
            (pl.col(k) * pl.col("_emig") * frequency).floor() for k in cohorts
        )
    local = subset.select(
        "id",
        "country_id",
        *GROUP_FIELDS,
        population=pl.sum_horizontal(*_COHORTS),
        arriving=arrivals.cast(pl.Int64),
        leaving=departures.cast(pl.Int64),
        years=frequency,
    )
    totals: dict[int, dict[str, Counter[int]]] = {}
    patch_cols: dict[str, list[object]] = {key: [] for key in ("id", *GROUP_FIELDS)}
    ids_changed: dict[str, bool] = dict.fromkeys(GROUPS, False)
    local_rows = cast(
        list[
            tuple[
                int,
                int,
                list[int],
                list[int],
                list[int],
                list[int],
                int,
                int,
                int,
                float,
            ]
        ],
        local.rows(),
    )
    for (
        rid,
        cid,
        rel_ids,
        rel_pops,
        lang_ids,
        lang_pops,
        pop,
        arriving,
        leaving,
        years,
    ) in local_rows:
        if cid not in totals:
            totals[cid] = {key: Counter() for key in GROUPS}
        patch_cols["id"].append(rid)
        for group, old_keys, old_counts, conv in (
            ("religion", rel_ids, rel_pops, 0.05),
            ("language", lang_ids, lang_pops, 0.1),
        ):
            keys, counts = group + "_ids", group + "_populations"
            previous = dict(zip(old_keys, old_counts, strict=True))
            weights, illegal = profiles[cid][group]
            updated = distribution(
                previous,
                weights,
                illegal,
                population=pop,
                arriving=arriving,
                leaving=leaving,
                years=years,
                conversion=conv,
            )
            totals[cid][group].update(updated)
            new_keys = list(updated)
            if not ids_changed[group] and new_keys != old_keys:
                ids_changed[group] = True
            patch_cols[keys].append(new_keys)
            patch_cols[counts].append(list(updated.values()))

    region_patch = _filter_unchanged_id_cols(patch_cols, ids_changed)
    country_patch = _collect_country_group_patch(totals, profiles)
    return _apply_group_patch(countries, country_patch), _apply_group_patch(
        regions, region_patch
    )
