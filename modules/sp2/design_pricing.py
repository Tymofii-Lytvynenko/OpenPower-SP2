"""Pure SDK 1.5.7 GDCLInterface::CalculateUnitCost pricing contract for runtime SP2 code."""

from __future__ import annotations

from struct import pack, unpack

# GSS v7 characteristic indices in public SDK argument order.
DESIGN_FIELDS: dict[str, int] = {
    "speed_and_maneuverability": 18,
    "sensors": 17,
    "gun_range": 12,
    "gun_precision": 11,
    "gun_damage": 10,
    "missile_payload": 14,
    "missile_range": 16,
    "missile_precision": 15,
    "missile_damage": 13,
    "stealth": 19,
    "countermeasures": 5,
    "armor": 0,
}

# Each unit type has a fixed base cost and a multiplier over a sum of powers.
# Digit positions follow DESIGN_FIELDS order; '0' excludes that characteristic.
_PRICE_CURVES: dict[int, tuple[int, int, str]] = {
    2: (500000, 1500, "444440000004"),
    3: (250000, 50000, "121223233002"),
    4: (250000, 15000, "120003233002"),
    5: (1000000, 1750, "444440000004"),
    6: (50000, 40000, "121220000002"),
    7: (2000000, 35000, "231223233522"),
    8: (1000000, 400000, "222220000022"),
    9: (2500000, 250000, "220003232022"),
    10: (2500000, 75000, "342334344533"),
    11: (1000000, 100000, "231223233522"),
    12: (5000000, 500000, "230003233633"),
    13: (2000000, 20000, "443445444044"),
    14: (7500000, 40000, "443445444044"),
    15: (10000000, 50000, "443445444044"),
    16: (50000000, 100000, "443445444044"),
    17: (25000000, 1500000, "340003333424"),
    18: (100000000, 5000000, "340003333424"),
    19: (1500000000, 3500000, "230005433033"),
    20: (1000000, 50000, "000000333030"),
}


def design_price(kind: int, levels: tuple[int, ...], infantry_value: float) -> float:
    """Return the REAL32 quoted for one unit before order modifiers."""
    if len(levels) != len(DESIGN_FIELDS) or any(not 0 <= x <= 10 for x in levels):
        raise ValueError("Invalid SP2 design characteristics")
    if kind == 1:
        value = float(infantry_value)
    else:
        if kind not in _PRICE_CURVES:
            raise ValueError(f"Unknown SP2 design type {kind}")
        base, rate, powers = _PRICE_CURVES[kind]
        value = float(
            base
            + rate
            * sum(
                level ** int(power)
                for level, power in zip(levels, powers, strict=True)
                if power != "0"
            )
        )
    return float(unpack("<f", pack("<f", value))[0])
