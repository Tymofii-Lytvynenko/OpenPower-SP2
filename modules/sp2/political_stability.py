"""Immediate proportional stability effects, SDK ChangeCountryStability."""

from sp2.systems.sp2_politics_system import (
    ANARCHY_LOWER_LIMIT,
    GVT_ANARCHY,
    evaluate_anarchy_transition,
)
from sp2.systems.sp2_random_events import real32


class PoliticalPolicyError(ValueError):
    """The complete policy transition cannot be applied."""


def relative_stability(row: dict, shock: float) -> float:
    if type(row.get("gvt_stability")) is not float:
        raise PoliticalPolicyError("Stability unavailable")
    current = row["gvt_stability"]
    if current is None or not 0 <= current <= 1:
        raise PoliticalPolicyError("Invalid stability")
    value = min(1.0, real32(real32(current) * real32(1.0 + real32(shock))))
    anarchic = row.get("gvt_type") == GVT_ANARCHY
    if not anarchic and value >= ANARCHY_LOWER_LIMIT:
        return value
    # Never commit only the numeric half of a required regime change.
    fields = ("gvt_type", "gvt_stability_expected", "freedom_of_speech", "freedom_of_demonstration")
    if not set(fields) <= row.keys():
        raise PoliticalPolicyError("Stability transition data unavailable")
    regime, expected, speech, demonstration = (row[key] for key in fields)
    if (
        type(regime) is not int or regime not in range(1, 10)
        or type(expected) is not float or not 0 <= expected <= 1
        or type(speech) is not bool or type(demonstration) is not bool
    ):
        raise PoliticalPolicyError("Invalid stability transition data")
    # Unlike the periodic update, immediate recovery requires both
    # measures above the upper threshold (SDK lines 3295–3310).
    tested = min(value, expected) if anarchic else value
    if evaluate_anarchy_transition(regime, tested, expected, speech, demonstration) != regime:
        raise PoliticalPolicyError("Government transition unavailable")
    return value
