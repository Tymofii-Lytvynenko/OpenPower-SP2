# Free Play control audit

Reproduce from the repository root in PowerShell, with the sibling engine installed:

```powershell
$env:PYTHONPATH = ".;modules;tests;../OpenPower-Core"
../OpenPower-Core/.venv/Scripts/python.exe tests/free_play_control_audit.py > $env:TEMP/free_play_control_audit.json
../OpenPower-Core/.venv/Scripts/python.exe -m pytest tests/test_free_play_control_audit.py -q
```

Each context renders 36 registered panels, the HUD and the context menu directly in a synthetic world. The JSON lists controls, enabled state, navigation and emitted action types with their operation tags. The summary identifies panels outside the observed navigation graph. The companion test cross-checks emitted actions against the [command inventory](free_play_command_audit.md).

| Context | Controls | Disabled | Enabled probes | No observed effect | Panels reached from HUD or context menu |
| --- | ---: | ---: | ---: | ---: | ---: |
| Own country | 297 | 60 | 237 | 19 | 33 |
| Foreign inspection | 206 | 87 | 119 | 9 | 24 |

Each enabled control receives an independent activation from the initial state. A probe without an observed effect produced no recorded host action or structural change. Local state can still change. Counts refer to records and include controls shared across contexts. This crawl cannot evaluate every later state, physical hit testing, graphics or keyboard shortcuts. Server execution and multi-step behavior require separate checks.

| Surface | Own controls | Own disabled | Own no observed effect | Foreign controls | Foreign disabled | Foreign no observed effect |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| ADVISOR_SETTINGS | 10 | 3 | 0 | 10 | 3 | 0 |
| BATTLE_OVERVIEW | 1 | 0 | 0 | 1 | 0 | 0 |
| BUDGET | 17 | 1 | 0 | 17 | 11 | 0 |
| CONSOLE | 3 | 1 | 0 | 3 | 1 | 0 |
| CONSTITUTIONAL_FORM | 5 | 2 | 0 | 5 | 5 | 0 |
| COUNTRY_MORE_INFO | 0 | 0 | 0 | 0 | 0 | 0 |
| COVERT_OPS | 8 | 4 | 0 | 0 | 0 | 0 |
| DATA_INSPECTOR | 1 | 0 | 0 | 1 | 0 | 0 |
| DEM | 2 | 0 | 0 | 0 | 0 | 0 |
| ECO | 4 | 0 | 0 | 4 | 0 | 0 |
| ECONOMIC_HEALTH | 7 | 1 | 0 | 7 | 7 | 0 |
| HISTORY | 0 | 0 | 0 | 0 | 0 | 0 |
| INSPECTOR | 2 | 0 | 0 | 2 | 0 | 0 |
| INTERNAL_LAWS | 16 | 2 | 2 | 15 | 12 | 2 |
| MAIL | 1 | 1 | 0 | 1 | 1 | 0 |
| MIGRATION | 16 | 2 | 2 | 15 | 12 | 2 |
| MIL | 11 | 0 | 0 | 10 | 9 | 0 |
| NEWS_LOG | 5 | 1 | 0 | 5 | 1 | 0 |
| NEW_TREATY | 13 | 9 | 0 | 0 | 0 | 0 |
| OBJECTIVES | 3 | 0 | 1 | 3 | 0 | 1 |
| POL | 3 | 0 | 0 | 3 | 1 | 0 |
| POLITICAL_OVERVIEW | 3 | 0 | 1 | 3 | 0 | 1 |
| RELATIONS | 2 | 0 | 0 | 2 | 0 | 0 |
| RESOURCES | 16 | 6 | 1 | 16 | 15 | 1 |
| SETTINGS | 3 | 0 | 0 | 3 | 0 | 0 |
| STRATEGIC_WARFARE | 1 | 0 | 0 | 0 | 0 | 0 |
| TOOLTIP_HELP | 2 | 0 | 0 | 2 | 0 | 0 |
| TRADE | 21 | 7 | 3 | 6 | 0 | 0 |
| TREATIES | 6 | 1 | 0 | 6 | 2 | 0 |
| UNIT_DESIGN | 5 | 0 | 1 | 0 | 0 | 0 |
| UNIT_LIST | 23 | 4 | 0 | 0 | 0 | 0 |
| UNIT_MARKET | 4 | 3 | 0 | 0 | 0 | 0 |
| UNIT_PRODUCTION | 13 | 4 | 1 | 0 | 0 | 0 |
| UNIT_RESEARCH | 12 | 1 | 2 | 0 | 0 | 0 |
| UNIT_RESERVES | 6 | 2 | 3 | 0 | 0 | 0 |
| WAR_LIST | 7 | 3 | 2 | 7 | 4 | 2 |
| `__context__` | 18 | 0 | 0 | 32 | 0 | 0 |
| `__hud__` | 27 | 2 | 0 | 27 | 3 | 0 |

## Findings and limits

- The own-country navigation graph reaches 33 of 36 panels from the HUD and context menu in this one-step-per-control synthetic crawl. `DEM`, `MIGRATION`, and `BATTLE_OVERVIEW` are not reached by those recorded edges. This is not proof they are unreachable: `DEM` is registered for the toggle bar in `modules/sp2/pillars.py`; `MIGRATION` is deliberately hidden from that bar and shares the Internal Laws implementation (`modules/sp2/politics_panels.py`); and an active globe battle can open `BATTLE_OVERVIEW` via `BattleOverview.activate` (`modules/sp2/battle_window.py`). Those paths are not exercised by this crawl. The foreign graph reaches 24 panels; the 12 remaining IDs include player-only military, laws and advisor routes, and require separate context-specific verification.
- A concrete presentation gap is the used-unit market 3D preview: `modules/sp2/military_ui_units.py` renders “3D preview unavailable”. The inventory also records no model preview for Unit Design (`docs/ui_port_inventory.md`, Block 11). This audit did not verify whether either omission blocks a transaction.
- The disabled `hud.system.chat` is explicitly disabled for the system strip and described as requiring multiplayer (`modules/sp2/system_strip.py`); `hud.country_status` is a disabled status indicator (`modules/sp2/client_presentation.py`). Selected advisor mode toggles are intentionally disabled by `not is_selected` (`modules/sp2/service_panels.py`); their disabled state does not establish missing advisor mechanics. Apply buttons, empty lists, selections and foreign editing have additional preconditions; consult the JSON for exact IDs. Their availability in later states is unverified here.
- The 19 own-country no-effect probes include active tabs, zero-floor trade draft controls, and read-only tables. Existing multi-step checks in `tests/test_ui_crawler_sp2.py` exercise resource selection and trade increment/decrement/clear, while other listed probes remain conditional or unverified. The initial no-effect result alone does not establish a broken button.
- `tests/test_ui_crawler_sp2.py` separately checks navigation targets, foreign actor isolation, server support for emitted actions, and several sequences. The [Block 14 checks](capability_verification_matrix.md#block-14-verification) reran those tests and exercised native input for setup, management and restore. A full native interaction pass over every panel and state remains open.

## Handler dispositions for every no-effect probe

These are the distinct ID/type pairs in the rerun; `identity` appears on both `INTERNAL_LAWS` and its `MIGRATION` alias, and some pairs appear in both contexts. Source tracing explains the probe result where possible; it does not substitute for a stateful user-flow test.

| ID and crawler kind | Handler and disposition |
| --- | --- |
| `identity.tab.language`, `identity.tab.religion` (`button_at`) | `IdentityGroups.draw`, `modules/sp2/politics_panels.py`: each assigns `self.kind`; language is the initial page. Religion can change that local field even when the synthetic render fingerprint does not reveal a difference. The populated group-ID test in `test_politics_dialogs.py` and draft checks in `test_internal_laws.py` passed. |
| `objectives.tab.description` (`button_at`) | `ObjectivesPanel.render` and `_content`, `modules/sp2/service_panels.py`: assigns index 0, the initial description page. Selecting the already active page is idempotent. |
| `political_overview.parties` (`table`) | `PoliticalOverview.render`, `modules/sp2/politics_panels.py`: the return value is unused; this table displays party rows, with no row action. |
| `resources.list` (`table`) | `ResourcesPanel.render`, `modules/sp2/economy_details.py`: uses the clicked row to select a resource or toggle a category. A default selection can be idempotent; the existing `test_multi_step_ui_flows_and_nested_dialogs` exercises both a different resource and a category toggle. The multi-step check passed. |
| `trade.offer.cash.down`, `trade.request.cash.down` (`button_state`) | `TradeSide.cash`, `modules/sp2/economy_details.py`: repeated adjustments have a zero minimum and the initial entries are zero. The existing multi-step test exercises down after up; the check passed. |
| `trade.cancel` (`button`) | `TradePanel.render` calls `reset` in `modules/sp2/economy_details.py`: clearing an empty draft is idempotent. The existing multi-step test clears a populated draft; the check passed. |
| `unit_design.tab.unit_view` (`button_at`) | `Design._catalog_tabs`, `modules/sp2/military_ui_units.py`: sets `statistics` false; Unit View is the default. |
| `unit_production.category.ground` (`toggle`) | `Production.render`, `modules/sp2/military_ui_units.py`: assigns the category and clears selection; ground is the initial category and no selection exists in this probe. |
| `unit_research.branch.ground` (`toggle`) and `unit_research.tab.technology` (`button_at`) | `Research._render_branch_tabs` and `_render_metrics`, `modules/sp2/military_panels.py`: assign the initial ground branch and technology page. |
| `unit_reserves.category.ground`, `.air`, `.strategic` (`button_at`) | `Inventory.reserves`, `modules/sp2/military_ui_units.py`: assigns the chosen category and clears selection. Ground starts selected; air and strategic may alter local category without a discernible fingerprint when lists are empty. Tests in `test_reserve_rows.py` check selection clearing after air and ground switches. `test_strategic_reserve.py` checks a populated strategic branch. |
| `war_list.attacker.width.9`, `war_list.defender.width.9` (`table`) | `WarList.render`, `modules/sp2/military_panels.py`: renders side membership tables and ignores their returns. The width suffix is derived from the longest displayed name, so it is data-dependent. |

## Disabled-control preconditions and actionable items

The complete disabled ID list is in the generated JSON. These source checks explain representative groups; they do not prove all disabled controls become usable in a suitable state.

- `laws.apply` requires an editable, nonempty law or group draft (`Laws._render_body`, `modules/sp2/politics_panels.py`); the incumbent party status is read-only (`Laws._party_table`, same module). Budget and economic-health Apply likewise depend on draft/pending state through their policy helpers. Foreign-country editing is intentionally restricted.
- `constitutional_form.capital` requires an owned country, available options, and a compatible government (`Constitution._render_controls`, `modules/sp2/politics_panels.py`). `covert_ops` actions use `CovertOps._render_actions` and `_action_reason`, `modules/sp2/military_panels.py`, which check selection, eligibility and pending dialogs/orders.
- Treaty conditions require a selected compatible treaty type (`_conditions`); edit/submit require a type, no pending request, and for submission ready conditions and a name (`Proposal.render`), in `modules/sp2/politics_ui_diplomacy.py`. Unit list, reserves and market commands require eligible selected units or stock, valid quantity, and order readiness (`Inventory.unit_list`, `Inventory.reserves`, `Market.render`, `modules/sp2/military_ui_units.py`).
- Actionable presentation gap: the used-unit market explicitly reports its 3D preview unavailable (`Market.render`, `modules/sp2/military_ui_units.py`). The inventory separately records the Unit Design model preview as absent. These are deferred under the current gameplay priority. No confirmed broken button was established by these initial-state probes. Eligibility of every disabled control in later world states remains unverified.
