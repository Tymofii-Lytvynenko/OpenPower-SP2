"""Causal cash-neutrality classification for comparative diplomacy trials (P0).

Distinguishes legitimate treaty-induced market/budget effects (isolated via a
diplomacy-only arm) from fiscal-policy confounding and unexplained cash losses,
while preserving unconditional solvency, reserve, and finite-value safeguards.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite

_CashArm = Mapping[int, Mapping[str, float]]


@dataclass(frozen=True)
class CashNeutralityRecord:
    country_id: int
    classification: str  # "ok" | "explained" | "confounded" | "unexplained"
    delta_fd_vs_fiscal: float
    delta_dip_vs_none: float
    residual: float
    tolerance: float


@dataclass(frozen=True)
class CashNeutralityReport:
    records: tuple[CashNeutralityRecord, ...]
    ok_count: int
    explained_count: int
    confounded_count: int
    unexplained_count: int

    @property
    def has_unexplained(self) -> bool:
        return self.unexplained_count > 0


def verify_hard_fiscal_safeguards(
    per_country: _CashArm,
    *,
    debt_limit: float = 25.0,
) -> list[str]:
    """Enforce unconditional solvency and finite-value safeguards."""
    if not isfinite(debt_limit) or debt_limit < 0:
        raise ValueError("Invalid debt limit")
    violations: list[str] = []
    for cid in sorted(per_country):
        row = per_country[cid]
        cash = float(row["cash"])
        # Applying max(1.0, tax) first conceals NaN and negative infinity.
        tax = float(row.get("tax", 1.0))
        if not isfinite(cash) or not isfinite(tax):
            violations.append(f"country {cid}: non-finite cash/tax")
            continue
        floor = -debt_limit * max(1.0, tax)
        if cash < floor:
            violations.append(f"country {cid}: solvency breach cash={cash:.2f} < -{debt_limit}*tax={floor:.2f}")
    return violations


def classify_cash_neutrality(
    *,
    ctrl_none: _CashArm,
    arm_fiscal: _CashArm,
    arm_dip_only: _CashArm,
    arm_fiscal_dip: _CashArm,
    country_ids: list[int],
    fiscal_traces_equal: Mapping[int, bool],
    rel_tax_tol: float = 0.01,
) -> CashNeutralityReport:
    """Classify per-country cash deltas using confound gating + dip-only isolation."""
    if not isfinite(rel_tax_tol) or rel_tax_tol < 0:
        raise ValueError("Invalid relative tax tolerance")
    for label, arm in (
        ("ctrl_none", ctrl_none), ("arm_fiscal", arm_fiscal),
        ("arm_dip_only", arm_dip_only), ("arm_fiscal_dip", arm_fiscal_dip),
    ):
        violations = verify_hard_fiscal_safeguards({cid: arm[cid] for cid in country_ids})
        if violations:
            raise ValueError(f"{label} failed fiscal safeguards: {', '.join(violations)}")
    records: list[CashNeutralityRecord] = []
    counts = {"ok": 0, "explained": 0, "confounded": 0, "unexplained": 0}

    for cid in sorted(country_ids):
        base_tax = max(1.0, float(ctrl_none[cid].get("tax", 1.0)))
        tol = rel_tax_tol * base_tax
        delta_fd = float(arm_fiscal_dip[cid]["cash"]) - float(arm_fiscal[cid]["cash"])
        delta_dip = float(arm_dip_only[cid]["cash"]) - float(ctrl_none[cid]["cash"])
        residual = delta_fd - delta_dip
        if not all(isfinite(value) for value in (tol, delta_fd, delta_dip, residual)):
            raise ValueError(f"country {cid}: non-finite cash comparison")

        if delta_fd >= -tol:
            cls = "ok"
        elif not fiscal_traces_equal.get(cid, False):
            cls = "confounded"
        elif abs(residual) <= tol:
            cls = "explained"
        else:
            cls = "unexplained"

        counts[cls] += 1
        records.append(
            CashNeutralityRecord(
                country_id=cid,
                classification=cls,
                delta_fd_vs_fiscal=round(delta_fd, 2),
                delta_dip_vs_none=round(delta_dip, 2),
                residual=round(residual, 2),
                tolerance=round(tol, 2),
            )
        )

    return CashNeutralityReport(
        records=tuple(records),
        ok_count=counts["ok"],
        explained_count=counts["explained"],
        confounded_count=counts["confounded"],
        unexplained_count=counts["unexplained"],
    )
