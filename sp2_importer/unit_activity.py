"""v7 unit mover queues preceding the separately validated production checkpoint."""

import struct
from collections.abc import Iterator
from dataclasses import dataclass
from math import isfinite, isnan
from typing import cast

import polars as pl

from sp2_importer.mid_campaign_decoder import (
    SP2CombatArenaRecord,
    parse_combat_arenas,
)
from sp2_importer.save_importer import GolemBufferReader


@dataclass(frozen=True)
class UnitActivityData:
    deadlines: dict[int, float]
    training: pl.DataFrame
    bombarding_groups: tuple[int, ...]
    arenas: tuple[SP2CombatArenaRecord, ...]


# SDK 1.5.7 sp2_unit_mover.h:40–44 and sp2_data_access_layer.h:83–89.
# The deployment timestamp is an aligned REAL64. Require the next block
# boundary to agree before using any decoded deadline.
_DEPLOY = struct.Struct("<I4xd")
_TRAIN = struct.Struct("<IffI")


def _after_reserves(
    data: bytes,
    end: int,
    countries: int,
    reserves: pl.DataFrame,
) -> GolemBufferReader:
    # GUnitMover::OnSave follows variable-length paths. Match the entire
    # country-indexed reserve vector including nulls for destroyed countries.
    if not 0 < end <= len(data) or not 0 < countries <= end // 4:
        raise ValueError("Invalid v7 mover boundary")
    ids = [0] * countries
    for owner, group in reserves.select("owner_id", "group_id").iter_rows():
        if not 1 <= owner <= countries or ids[owner - 1] or not 0 < group < 2**32:
            raise ValueError("Invalid reserve group in v7 mover")
        ids[owner - 1] = group
    anchor = struct.pack(f"<{countries + 1}I", countries, *ids)
    start = data.find(anchor, 0, end)
    if start < 0 or data.find(anchor, start + 1, end) >= 0:
        raise ValueError("Missing or ambiguous v7 reserve vector")
    return GolemBufferReader(data, start + len(anchor))


def _deadlines(
    reader: GolemBufferReader,
    countries: int,
    deploying: pl.DataFrame,
    *,
    allow_stalled_deadlines: bool = False,
) -> dict[int, float]:
    if reader.read_u32() != countries:
        raise ValueError("Invalid v7 deployment country count")
    owners = dict(deploying.select("group_id", "owner_id").iter_rows())
    if len(owners) != deploying.height:
        raise ValueError("Duplicate deploying group")
    due: dict[int, float] = {}
    for owner in range(1, countries + 1):
        count = reader.read_u32()
        if count > len(owners) - len(due):
            raise ValueError("Excess v7 deployment records")
        for group, deadline in cast(
            Iterator[tuple[int, float]],
            _DEPLOY.iter_unpack(reader.read_bytes(count * _DEPLOY.size)),
        ):
            if owners.get(group) != owner or group in due:
                raise ValueError("Invalid v7 deployment record")
            if allow_stalled_deadlines and isnan(deadline):
                # Original SP2 v7 can persist NaN deadlines when AI deployment
                # divides by zero (observed in usa_02.08_2002_war_canada.gss);
                # SP2's `deadline < GameTime()` is always false, matching 0.0 here.
                due[group] = 0.0
                continue
            if not isfinite(deadline) or deadline <= 0:
                raise ValueError("Invalid v7 deployment record")
            due[group] = deadline
    if len(due) != len(owners):
        raise ValueError("Missing v7 deployment deadline")
    return due


def _courses(
    reader: GolemBufferReader, day: float, available: pl.DataFrame
) -> pl.DataFrame:
    count = reader.read_u32()
    if count > available.height:
        raise ValueError("Excess v7 training records")
    schema = {
        "unit_id": pl.Int64,
        "owner_id": pl.Int64,
        "previous_training": pl.Int64,
        "target_training": pl.Int64,
        "start_day": pl.Float64,
        "completion_day": pl.Float64,
    }
    if not count:
        return pl.DataFrame(schema=schema)
    rows = _TRAIN.iter_unpack(reader.read_bytes(count * _TRAIN.size))
    courses = pl.DataFrame(
        rows,
        orient="row",
        schema={
            "unit_id": pl.Int64,
            "completion_day": pl.Float64,
            "start_day": pl.Float64,
            "previous_training": pl.Int64,
        },
    )
    # Only an unlisted reserve stack at its previous grade can be credited.
    checked = courses.join(
        available.select("unit_id", "owner_id", "training"),
        on="unit_id",
        how="inner",
        maintain_order="left",
    ).filter(
        pl.col("unit_id").is_unique(),
        pl.col("training") == pl.col("previous_training"),
        pl.col("previous_training") < 3,
        pl.col("completion_day").is_finite(),
        pl.col("start_day").is_between(0, pl.lit(day, pl.Float32)),
        pl.col("start_day") < pl.col("completion_day"),
    )
    if checked.height != count:
        raise ValueError("Invalid v7 reserve training record")
    return checked.with_columns(target_training=pl.col("previous_training") + 1).select(
        *schema
    )


def unit_activity_full(
    data: bytes,
    *,
    end: int,
    day: float,
    countries: int,
    reserves: pl.DataFrame,
    deploying: pl.DataFrame,
    available: pl.DataFrame,
    allow_stalled_deadlines: bool = True,
) -> UnitActivityData:
    """Read deployment deadlines, training courses, bombarding fleets, and combat arenas."""
    reader = _after_reserves(data, end, countries, reserves)
    deadlines = _deadlines(
        reader, countries, deploying, allow_stalled_deadlines=allow_stalled_deadlines
    )
    training = _courses(reader, day, available)
    bombard_cnt = reader.read_u32()
    if bombard_cnt > 10_000:
        raise ValueError(f"Invalid bombarding group count={bombard_cnt}")
    bombarding_groups = tuple(reader.read_u32() for _ in range(bombard_cnt))
    arena_cnt = reader.read_u32()
    arenas = parse_combat_arenas(reader, arena_cnt) if arena_cnt else ()
    if reader.pos != end:
        raise ValueError("Unverified v7 mover boundary or active combat arena")
    return UnitActivityData(
        deadlines=deadlines,
        training=training,
        bombarding_groups=bombarding_groups,
        arenas=arenas,
    )


def unit_activity(
    data: bytes,
    *,
    end: int,
    day: float,
    countries: int,
    reserves: pl.DataFrame,
    deploying: pl.DataFrame,
    available: pl.DataFrame,
) -> tuple[dict[int, float], pl.DataFrame]:
    """Read only the queues in GUnitMover::OnSave, sp2_unit_mover.cpp:2838–2864."""
    activity = unit_activity_full(
        data,
        end=end,
        day=day,
        countries=countries,
        reserves=reserves,
        deploying=deploying,
        available=available,
        allow_stalled_deadlines=False,
    )
    return activity.deadlines, activity.training
