"""Automated SDK 1.5.7 constant & enum drift guard.

Always validates internal SP2 Python constant invariants on CI. When a local
SP2-SDK-1.5.7 reference tree is installed under %LOCALAPPDATA%/OpenPower-Ref,
also parses the C++ header definitions directly and asserts 1-to-1 numeric
equality so enums and gameplay constants can never silently drift from SDK 1.5.7.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from sp2.cell_effects import (
    CIVILIAN,
    MILITARY,
    MISSION_ESPIONAGE,
    MISSION_SABOTAGE,
)
from sp2.design_pricing import DESIGN_FIELDS
from sp2.internal_laws import LAW_FIELDS
from sp2.systems import sp2_covert, sp2_diplomacy, sp2_military_status
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES

from sp2_importer.design_prices import DESIGN_FIELDS as IMPORTER_DESIGN_FIELDS

_COMMENT_RE = re.compile(r"//.*?$|/\*.*?\*/", re.DOTALL | re.MULTILINE)
_FLOAT_CONST_RE = re.compile(
    r"const\s+(?:REAL32|REAL64|INT32|UINT32)\s+(\w+)\s*=\s*([-+]?\d+(?:\.\d*)?|\.\d+)f?\s*;"
)


def _locate_sdk_common_lib() -> Path | None:
    override = os.environ.get("OPENPOWER_SP2_SDK_DIR")
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override) / "includes" / "common_lib")
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.append(
            Path(local_app)
            / "OpenPower-Ref"
            / "SP2-SDK-1.5.7"
            / "SDK1.5.7"
            / "includes"
            / "common_lib"
        )
    for path in candidates:
        if path.is_dir():
            return path
    return None


def _parse_cpp_namespace_enum(header: Path, namespace: str) -> dict[str, int]:
    """Parse `namespace <name> { enum Enum { ... }; }` into {member: int}."""
    text = _COMMENT_RE.sub("", header.read_text(encoding="latin-1"))
    pattern = re.compile(
        rf"namespace\s+{re.escape(namespace)}\s*\{{.*?enum\s+\w*\s*\{{(.*?)\}}\s*;",
        re.DOTALL,
    )
    match = pattern.search(text)
    if match is None:
        raise AssertionError(f"Enum namespace {namespace} not found in {header}")
    body = match.group(1)
    values: dict[str, int] = {}
    current = 0
    for raw_entry in body.split(","):
        entry = raw_entry.strip()
        if not entry:
            continue
        if "=" in entry:
            name_part, rhs_part = (part.strip() for part in entry.split("=", 1))
            current = values[rhs_part] if rhs_part in values else int(rhs_part, 0)
            values[name_part] = current
            current += 1
        else:
            values[entry] = current
            current += 1
    return values


def _parse_cpp_numeric_constants(header: Path) -> dict[str, float]:
    text = _COMMENT_RE.sub("", header.read_text(encoding="latin-1"))
    return {name: float(raw_val) for name, raw_val in _FLOAT_CONST_RE.findall(text)}


def _require_sdk() -> Path:
    path = _locate_sdk_common_lib()
    if path is None:
        pytest.skip("Local SP2-SDK-1.5.7 headers not installed")
    return path


def test_python_constant_tables_internal_consistency() -> None:
    """Unconditional internal sanity checks for SP2 constant tables."""
    assert len(LAW_FIELDS) == 9
    assert len(set(LAW_FIELDS)) == 9
    assert len(SP2_RESOURCE_PREFIXES) == 27
    assert len(set(SP2_RESOURCE_PREFIXES)) == 27
    assert DESIGN_FIELDS == IMPORTER_DESIGN_FIELDS
    assert len(DESIGN_FIELDS) == 12
    assert sp2_covert.TRAINING_LADDER == (0, 1000, 2500, 10000)


@pytest.mark.sdk_ref
def test_sdk_treaty_type_enum_matches_python() -> None:
    sdk = _require_sdk()
    sdk_vals = _parse_cpp_namespace_enum(sdk / "sp2_constants.h", "ETreatyType")
    expected = {
        "Alliance": sp2_diplomacy.TREATY_ALLIANCE,
        "War": sp2_diplomacy.TREATY_WAR,
        "MilitaryAccess": sp2_diplomacy.TREATY_MILITARY_ACCESS,
        "EconomicPartnership": sp2_diplomacy.TREATY_ECONOMIC_PARTNERSHIP,
        "CommonMarket": sp2_diplomacy.TREATY_COMMON_MARKET,
        "EconomicAid": sp2_diplomacy.TREATY_ECONOMIC_AID,
        "AssumeForeignDebt": sp2_diplomacy.TREATY_FOREIGN_DEBT,
        "EconomicEmbargo": sp2_diplomacy.TREATY_ECONOMIC_EMBARGO,
        "WeaponTrade": sp2_diplomacy.TREATY_WEAPON_TRADE,
        "WeaponTradeEmbargo": sp2_diplomacy.TREATY_WEAPON_TRADE_EMBARGO,
        "ResearchPartnership": sp2_diplomacy.TREATY_RESEARCH_PARTNERSHIP,
    }
    for name, py_val in expected.items():
        assert sdk_vals[name] == py_val, (
            f"ETreatyType::{name} drift: SDK={sdk_vals[name]}, Python={py_val}"
        )


@pytest.mark.sdk_ref
def test_sdk_internal_laws_and_resources_enums_match_python() -> None:
    sdk = _require_sdk()
    laws = _parse_cpp_namespace_enum(sdk / "sp2_constants.h", "EInternalLaws")
    law_names = [k for k in laws if k != "ItemCount"]
    assert len(law_names) == len(LAW_FIELDS)
    assert laws["ItemCount"] == len(LAW_FIELDS)

    resources = _parse_cpp_namespace_enum(sdk / "sp2_constants.h", "EResources")
    res_names = [k for k in resources if k != "ItemCount"]
    assert len(res_names) == len(SP2_RESOURCE_PREFIXES)
    assert resources["ItemCount"] == len(SP2_RESOURCE_PREFIXES)


@pytest.mark.sdk_ref
def test_sdk_military_status_enum_matches_python() -> None:
    sdk = _require_sdk()
    status = _parse_cpp_namespace_enum(sdk / "sp2_constants.h", "EMilitaryStatus")
    expected = {
        "Parked": sp2_military_status.STATUS_PARKED,
        "Ready": sp2_military_status.STATUS_READY,
        "Fortified": sp2_military_status.STATUS_FORTIFIED,
        "Moving": sp2_military_status.STATUS_MOVING,
        "InDeployement": sp2_military_status.STATUS_DEPLOYING,
        "Attacking": sp2_military_status.STATUS_ATTACKING,
        "Training": sp2_military_status.STATUS_TRAINING,
        "Upgrading": sp2_military_status.STATUS_UPGRADING,
        "ForSale": sp2_military_status.STATUS_FOR_SALE,
        "InTransit": sp2_military_status.STATUS_IN_TRANSIT,
        "ReadyToDeploy": sp2_military_status.STATUS_READY_TO_DEPLOY,
    }
    for name, py_val in expected.items():
        assert status[name] == py_val, (
            f"EMilitaryStatus::{name} drift: SDK={status[name]}, Python={py_val}"
        )


@pytest.mark.sdk_ref
def test_sdk_covert_enums_and_timers_match_python() -> None:
    sdk = _require_sdk()
    header = sdk / "sp2_covert_actions_cell.h"

    states = _parse_cpp_namespace_enum(header, "ECovertActionsCellState")
    assert states["InCreation"] == sp2_covert.CELL_STATE_IN_CREATION
    assert states["Dormant"] == sp2_covert.CELL_STATE_DORMANT
    assert states["GettingReady"] == sp2_covert.CELL_STATE_GETTING_READY
    assert states["Active"] == sp2_covert.CELL_STATE_ACTIVE
    assert states["Training"] == sp2_covert.CELL_STATE_TRAINING
    assert states["InTransit"] == sp2_covert.CELL_STATE_IN_TRANSIT
    assert states["PreparingMission"] == sp2_covert.CELL_STATE_PREPARING_MISSION
    assert states["ReadyToExecute"] == sp2_covert.CELL_STATE_READY_TO_EXECUTE

    training = _parse_cpp_namespace_enum(header, "ECovertActionCellTraining")
    assert training["Recruit"] == sp2_covert.TRAINING_RECRUIT
    assert training["Regular"] == sp2_covert.TRAINING_REGULAR
    assert training["Veteran"] == sp2_covert.TRAINING_VETERAN
    assert training["Elite"] == sp2_covert.TRAINING_ELITE

    missions = _parse_cpp_namespace_enum(header, "ECovertActionsMissionType")
    assert missions["Sabotage"] == MISSION_SABOTAGE
    assert missions["SocialUpheaval"] == sp2_covert.MISSION_SOCIAL_UPHEAVAL
    assert missions["Assassination"] == sp2_covert.MISSION_ASSASSINATION
    assert missions["Espionage"] == MISSION_ESPIONAGE
    assert missions["Terrorism"] == sp2_covert.MISSION_TERRORISM
    assert missions["CoupEtat"] == sp2_covert.MISSION_COUP_ETAT

    complexity = _parse_cpp_namespace_enum(header, "ECovertActionsMissionComplexity")
    assert complexity["Low"] == sp2_covert.COMPLEXITY_LOW
    assert complexity["Medium"] == sp2_covert.COMPLEXITY_MEDIUM
    assert complexity["High"] == sp2_covert.COMPLEXITY_HIGH

    sector = _parse_cpp_namespace_enum(header, "ECovertActionsTargetSector")
    assert sector["Civilian"] == CIVILIAN
    assert sector["Military"] == MILITARY

    consts = _parse_cpp_numeric_constants(header)
    assert (
        consts["c_fCovertActionCellCreationTimeDays"] == sp2_covert.CELL_CREATION_DAYS
    )
    assert (
        consts["c_fCovertActionsCellGettingReadyTimeDays"]
        == sp2_covert.CELL_GETTING_READY_DAYS
    )
    assert (
        consts["c_fCovertActionsCellTrainingOneLevelDays"]
        == sp2_covert.CELL_TRAINING_DAYS
    )
    assert (
        consts["c_fCovertActionsCellInTransitDays"] == sp2_covert.CELL_IN_TRANSIT_DAYS
    )
    assert (
        consts["c_fCovertActoinsCellPreparingMissionDays"]
        == sp2_covert.CELL_PREPARING_MISSION_DAYS
    )


@pytest.mark.sdk_ref
def test_sdk_diplomacy_numeric_constants_match_python() -> None:
    sdk = _require_sdk()
    consts = _parse_cpp_numeric_constants(sdk / "sp2_constants.h")
    expected = {
        "c_fHumanDevelopmentCollaborationTreatyBonus": sp2_diplomacy.HD_COLLAB_TREATY_BONUS,
        "c_fYearlyRelationsGainCulturalExchange": sp2_diplomacy.CULTURAL_EXCHANGE_RELATION_GAIN,
        "c_fYearlyRelationsGainNobleCause": sp2_diplomacy.NOBLE_CAUSE_RELATION_GAIN,
        "c_fYearlyRelationsLossNobleCause": sp2_diplomacy.NOBLE_CAUSE_RELATION_LOSS,
        "c_fIterationPeriodNukeNews": sp2_diplomacy.PRESSURE_LOSS_PERIOD_DAYS,
        "c_fRelationLossAnnualyFromPressure": sp2_diplomacy.PRESSURE_ANNUAL_RELATION_LOSS,
        "c_fRelationLossAnnualyFromMilitaryRemoval": sp2_diplomacy.PRESSURE_ANNUAL_RELATION_LOSS_MILITARY_REMOVAL,
        "c_fRelationsDifferenceInLaw": sp2_diplomacy.RELATIONS_DIFF_IN_LAW,
        "c_fRelationsDifferenceEconomyIdeology": sp2_diplomacy.RELATIONS_DIFF_ECON_IDEOLOGY,
    }
    for name, py_val in expected.items():
        assert consts[name] == pytest.approx(py_val), (
            f"SDK constant {name} drift: SDK={consts[name]}, Python={py_val}"
        )
