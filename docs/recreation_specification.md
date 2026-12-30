# OpenPower-SP2 Recreation Specification & Backlog

This specification organizes SuperPower 2 (v1.5.7) gameplay recreation by domain, distinguishing **verified source data**, **SDK 1.5.7 technical references**, **known original bugs**, and **unresolved semantics**.

## Reference & Licensing Boundaries
- **Primary technical reference**: Official SuperPower 2 SDK 1.5.7 (`SDK1.5.7.zip`), extracted to an isolated external local directory (`%LOCALAPPDATA%\OpenPower-Ref\SP2-SDK-1.5.7`), outside all Git repositories.
- **Licensing**: GolemLabs' `Server/` and `Client/` C++ source files carry proprietary copyright notices (`Copyright (C) 2003, Laboratoires Golemlabs Inc.`) with no open-source redistribution license (only third-party FreeImage/Xerces notices are open-source). SDK code is strictly read-only technical reference — never committed, redistributed, or mechanically translated.
- **Secondary reference**: HDM is treated only as a secondary reference for documented bug fixes and optional improvements, not as the vanilla SP2 baseline.

## 0. Verified Simulation Scheduling (SDK 1.5.7: `Server/Include/sp2_world_behavior.h`)
- **Persistent clocks**: `m_fNextIteration`, `m_fNextNewsIteration`, `m_fNextRelationsTreatiesIteration`, `m_fLastBudgetIteration`, `m_fLastStabilityApprovalIteration`, `m_fLastNukeReadyIteration`, `m_fFrequency` (`(0..1]` year fraction), `m_fIMFfunds`, `m_iInternalCounter`.
- **Global passes**: `IterateBudget`, `IterateChangingVariables` (stability/approval), `IterateIMF`, `IterateForElections`, `IterateTreatiesSuspension`, `IterateNuclearResearchLevel`, `ExecuteMarket` (common-market treaties then global market).
- **Per-country & per-region passes (`CountryIterate`)**: `Iterate_Population`, `Iterate_Telecom_Level`, `Iterate_Infrastructure`, `Iterate_Production`, `Iterate_Tourism`, `Iterate_Demand`, `Iterate_Gvt_Approval_Expected`, `Iterate_Gvt_Stability_Expected`, `Iterate_Corruption_Expected`, `VerifyEconomicFailure` / `BankruptCountry`, `RandomEvents`.

## 1. World Geography & Territorial Ownership
- **Source tables**: `COUNTRY` (194 rows), `REGION` (2,604 rows), `CITIES` (3,347 rows), `data/map/region.graph` (6,160 nodes, 311,358 edges in the loose file).
- **Verified relationships**:
  - `REGION.COUNTRY_ID` -> `COUNTRY.ID` (political owner); `REGION.MILITARY_OWNER_ID` -> military occupier.
  - `CITIES.REGION_ID` -> `REGION.ID`.
  - The [map audit](spec/native_client.md) accounts for graph IDs 0 through 2605. Live saves exclude ocean and Antarctica. The stock database omits Vatican.
  - Administrative faces and their oriented edges define territorial surfaces.
- **Unresolved** Exact bitmask semantics of extended edge flags and weights.

## 2. Demographics, Languages & Religions
- **Source tables**: `LANGUAGE` (245), `LANGUAGES` (8,251), `LANGUAGES_STATUS` (161), `RELIGION` (77), `RELIGIONS` (8,587), `RELIGIONS_STATUS` (40), `REGION` population columns.
- **Dependencies**: World Geography (`COUNTRY`, `REGION`).
- **Unresolved**: Exact birth/death/migration formulas and assimilation rates.

## 3. Economy, Resources & Production
- **Source tables**: `RESOURCES` (194 × 244 cols), `RESOURCE_NAME` (27), `COUNTRY` fiscal/tax/debt columns.
- **Dependencies**: World Geography, Demographics.
- **Known original bugs to document separately**: SP2's original resource trade/inflation edge cases and overflow thresholds.

## 4. Politics, Governments & Parties
- **Source tables**: `GVT_TYPE` (9), `PARTIES` (2,143), `STATUS` (7), `COUNTRY` stability/approval/law columns.
- **Dependencies**: Demographics, Economy.

## 5. Diplomacy, Relations & Treaties
- **Source tables**: `RELATIONS` (194 × 195 matrix), `TREATY` (114), `TREATY_MEMBER` (5,017), `TREATY_CONDITION` (218).
- **Dependencies**: World Geography, Politics.

## 6. Military Units, Groups, Designs, Research & Missiles
- **Source tables**: `UNITS` (9,362), `UNIT_GROUPS` (1,594), `GROUP_UNIT` (9,362), `DESIGN` (1,022), `DESIGN_FORMAT` (4,024), `MISSILE` (4,416), `SELLING_UNITS` (540), `RESEARCH` (194 × 101), `data/military/unit_types.xml`, `sp2_cfg_server.xml` (`NukeSpeed=3`, `MaxProductionMoneyPerDay=2000000`, `COMBAT_ITERATION_PERIOD=0.1`).
- **Dependencies**: World Geography (`region.graph` navigation), Economy, Diplomacy.

## 7. Covert Operations
- **Source tables**: `COV_OPS_CELL` (846).
- **Dependencies**: Politics, Diplomacy, Economy.

## 8. Localization
- **Source tables**: `StringTable.*.gst` (18,657 English entries), `RDB$STRINGTABLE_RELATION_FIELDS` (11 column mappings).
- **Status**: Verified and decoded.

## Dependency-Aware Implementation Backlog
1. **Milestone A (Done)**: Read-only discovery, Firebird 1.5 SQL extraction (28/28 tables), `.gst` + `region.graph` parsing, domain normalization, `catalog.json`, referential-integrity validation.
2. **Milestone B (Next)**: Complete migration of 248 `modules.base`-coupled tests from `OpenPower/tests/` into `OpenPower-Base/tests/` and remove `OpenPower/modules/base`; connect `sp2_territories` / `sp2_countries` to OpenPower's map renderer and inspection panel.
3. **Milestone C**: Demographics & Economy systems (verified against SP2 `RESOURCES` & `COUNTRY` baselines).
4. **Milestone D**: Politics, Diplomacy, Treaties & Military/Combat systems.
