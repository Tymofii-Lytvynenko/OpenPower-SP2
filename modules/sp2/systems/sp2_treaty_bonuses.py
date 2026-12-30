"""Authoritative runtime Economic Partnership bonus calculation for OpenPower-SP2.

Verified against SDK 1.5.7 Server/Source/sp2_data_access_layer.cpp:2059-2105
(GDataAccessLayerServer::UpdateEconomicPartnershipBonus) and sp2_constants.h:753-754:
- Only active treaties (is_active == True) of type ETreatyType::EconomicPartnership (6) contribute.
- Only active, non-suspended Side A members participate.
- For each resource i in 0..26:
    ratio = min((max_production[i] + 1.0) / (country_production[i] + 1.0), 10.0)
    if ratio > 1.0:
        bonus[cid][i] += 0.001 * ratio / 10.0
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

ECONOMIC_PARTNERSHIP_TREATY_TYPE = 6
MAX_LARGER_SIZE_EP = 10.0
GAIN_FOR_MAX_SIZE_EP = 0.001
RESOURCE_COUNT = 27


def compute_economic_partnership_bonuses(
    treaties: Sequence[tuple[int, bool, Sequence[int]]],
    production_by_country: Mapping[int, Sequence[float]],
    *,
    reset_max_per_treaty: bool = False,
) -> dict[int, list[float]]:
    """Compute per-country 27-resource Economic Partnership production growth bonuses.

    Args:
        treaties: Sequence of (treaty_type, is_active, active_side_a_members).
        production_by_country: Mapping country_id -> 27-element resource production sequence.
        reset_max_per_treaty: SDK 1.5.7 initializes l_pMaxProduction once before the treaty
            loop (False). Keep default False for vanilla SP2 1.5.7 fidelity.

    Returns:
        Mapping country_id -> 27-element float bonus list (0.0 when no active partnership).
    """
    production = np.asarray(list(production_by_country.values()), dtype=np.float64)
    bonuses = economic_partnership_matrix(
        treaties, list(production_by_country), production, reset_max_per_treaty=reset_max_per_treaty
    )
    return dict(zip(production_by_country, bonuses.tolist(), strict=True))


def economic_partnership_matrix(
    treaties: Sequence[tuple[int, bool, Sequence[int]]],
    country_ids: Sequence[int],
    production: np.ndarray,
    *,
    reset_max_per_treaty: bool = False,
) -> np.ndarray:
    """Preserve the resource table's row and column order across the numeric pass."""
    indices = {cid: i for i, cid in enumerate(country_ids)}
    bonuses = np.zeros((len(country_ids), RESOURCE_COUNT), dtype=np.float64)
    groups = [
        [indices[cid] for cid in members if cid in indices]
        for kind, active, members in treaties
        if active and kind == ECONOMIC_PARTNERSHIP_TREATY_TYPE
    ]
    groups = [group for group in groups if group]
    if not groups:
        return bonuses

    # Reduce the 27 resources together. The default SDK maximum carries
    # forward across agreements, so both group and addition order matter.
    lengths = np.array([len(group) for group in groups], dtype=np.intp)
    starts = lengths.cumsum() - lengths
    members = np.array([i for group in groups for i in group], dtype=np.intp)
    enrolled = production[members]
    maxima = np.fmax.reduceat(enrolled, starts, axis=0)
    np.fmax(maxima, 0.0, out=maxima)
    if not reset_max_per_treaty:
        np.maximum.accumulate(maxima, axis=0, out=maxima)
    if np.any(enrolled == -1.0):
        raise ZeroDivisionError("float division by zero")
    ratios = (np.repeat(maxima, lengths, axis=0) + 1.0) / (enrolled + 1.0)
    np.minimum(ratios, MAX_LARGER_SIZE_EP, out=ratios)
    gains = np.where(ratios > 1.0, GAIN_FOR_MAX_SIZE_EP * ratios / MAX_LARGER_SIZE_EP, 0.0)
    np.add.at(bonuses, members, gains)
    return bonuses
