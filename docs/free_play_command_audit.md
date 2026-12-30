# Free Play command source inventory

Block 14.3 adds seven player paths to the 61 found in 14.2. Of 70 audited operations, 68 now have UI paths. Two deliberately remain outside player dispatch. These counts describe operations, not a percentage of completed gameplay. Automatic checkpoints are internal. The player's explicit save action is included.

Run from the SP2 root with the sibling engine environment and module paths.

```powershell
$env:PYTHONPATH = 'modules;.;../OpenPower-Core'
../OpenPower-Core/.venv/Scripts/python.exe tests/free_play_command_audit.py > $env:TEMP/sp2-free-play-commands.json
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -q tests/test_free_play_command_audit.py
```

The JSON combines the dispatch inventory with the reviewed classification below.
`ui` identifies a source-level entry point. Check visibility,
enabled state and execution separately. `gap` means no client binding was located in the
inspected source, not proof that no alternative interaction exists.
`unsupported` identifies tags rejected by the interactive military adapter
despite domain handlers.

The audit test compares this table with the executable inventory. It also submits both unsupported tags as the actual player to a synthetic interactive session. Each returned `Unsupported military action` without changing table revisions.

The catalog inherits the command matrix dispatch-pattern limitations. It
includes tagged subactions, but does not enumerate every domestic field, treaty
type, resource, argument or eligibility condition. The test checks that every
discovered operation has a reviewed entry and its source anchor exists; it does
not prove reachability or catch every new UI path. JSON dynamic expressions
require reinspection when edited. Workflows in `tests/native_cells.py`,
`tests/native_trade.py`, and `tests/native_client_smoke.py` exercise selected
controls; this review does not claim those workflows were run here.

| Command | Classification | Entry or finding | Source anchor |
| --- | --- | --- | --- |
| `ActionSaveGame` | ui | F3 quick save or save dialog | [`client_presentation.py:207`](../modules/sp2/client_presentation.py#L207) |
| `ActionSetGameSpeed` | ui | Hourglass → speed level | [`client_presentation.py:284`](../modules/sp2/client_presentation.py#L284) |
| `ActionSetPaused` | ui | Hourglass → Pause or Resume | [`client_presentation.py:284`](../modules/sp2/client_presentation.py#L284) |
| `AdvisorPlanDecisionAction` | ui | Advisor plan → accept or reject | [`service_panels.py:262`](../modules/sp2/service_panels.py#L262) |
| `AdvisorSettingsAction` | ui | Advisor settings → Apply | [`service_panels.py:359`](../modules/sp2/service_panels.py#L359) |
| `BudgetAction` | ui | Budget Apply | [`budget_panel.py:143`](../modules/sp2/budget_panel.py#L143) |
| `CapitalAction` | ui | Capital and martial law form → Apply | [`politics_panels.py:191`](../modules/sp2/politics_panels.py#L191) |
| `ChangeAIAggressiveness` | ui | Settings → Profile → AI aggressiveness → Apply | [`service_panels.py:543`](../modules/sp2/service_panels.py#L543) |
| `ConstitutionalAction` | ui | Government or party change → confirm | [`politics_panels.py:185`](../modules/sp2/politics_panels.py#L185) |
| `DomesticAction` | ui | Budget Apply | [`budget_panel.py:143`](../modules/sp2/budget_panel.py#L143) |
| `InternalLawsAction` | ui | Internal Laws → Apply | [`politics_panels.py:742`](../modules/sp2/politics_panels.py#L742) |
| `ManageForeignCountries` | ui | New Session → AI for other countries, or paused hourglass → Enable or Stop AI | [`client_presentation.py:315`](../modules/sp2/client_presentation.py#L315) |
| `ProductionIncreaseAction` | ui | Increase production Apply | [`production_dialog.py:143`](../modules/sp2/production_dialog.py#L143) |
| `ResearchAction` | ui | Unit Research → Apply | [`military_panels.py:265`](../modules/sp2/military_panels.py#L265) |
| `ResourcePolicyAction` | ui | Resources → policy settings → Apply | [`economy_details.py:137`](../modules/sp2/economy_details.py#L137) |
| `SP2CovertAction.activate_cell` | ui | Covert Operations → activate cell | [`cell_controls.py:208`](../modules/sp2/cell_controls.py#L208) |
| `SP2CovertAction.cancel_mission` | ui | Covert Operations → cancel mission | [`military_panels.py:449`](../modules/sp2/military_panels.py#L449) |
| `SP2CovertAction.create_cell` | ui | Covert Operations → create cell | [`military_panels.py:449`](../modules/sp2/military_panels.py#L449) |
| `SP2CovertAction.deploy_cell` | ui | Covert Operations → deploy cell | [`cell_controls.py:208`](../modules/sp2/cell_controls.py#L208) |
| `SP2CovertAction.disband_cell` | ui | Covert Operations → disband cell | [`military_panels.py:449`](../modules/sp2/military_panels.py#L449) |
| `SP2CovertAction.execute_mission` | ui | Covert Operations → execute mission | [`military_panels.py:449`](../modules/sp2/military_panels.py#L449) |
| `SP2CovertAction.prepare_mission` | ui | Covert Operations → prepare mission | [`cell_controls.py:360`](../modules/sp2/cell_controls.py#L360) |
| `SP2CovertAction.set_dormant` | ui | Covert Operations → set dormant | [`cell_controls.py:208`](../modules/sp2/cell_controls.py#L208) |
| `SP2CovertAction.train_cell` | ui | Covert Operations → train cell | [`military_panels.py:449`](../modules/sp2/military_panels.py#L449) |
| `SP2DiplomaticAction.annex_regions` | ui | Treaty proposal → annexation → confirm | [`politics_ui_diplomacy.py:1020`](../modules/sp2/politics_ui_diplomacy.py#L1020) |
| `SP2DiplomaticAction.create_treaty` | ui | Treaty proposal → confirm | [`politics_ui_diplomacy.py:1020`](../modules/sp2/politics_ui_diplomacy.py#L1020) |
| `SP2DiplomaticAction.join_treaty` | ui | Treaty details → join or accept | [`politics_ui_diplomacy.py:289`](../modules/sp2/politics_ui_diplomacy.py#L289) |
| `SP2DiplomaticAction.leave_treaty` | ui | Treaty details → leave or decline | [`politics_ui_diplomacy.py:289`](../modules/sp2/politics_ui_diplomacy.py#L289) |
| `SP2DiplomaticAction.sponsor_treaty` | ui | Treaty details → sponsor | [`politics_ui_diplomacy.py:595`](../modules/sp2/politics_ui_diplomacy.py#L595) |
| `SP2DiplomaticAction.suspend_member` | ui | Treaty details → Manage → select member → Suspend member → Confirm | [`treaty_management_ui.py:90`](../modules/sp2/treaty_management_ui.py#L90) |
| `SP2DiplomaticAction.terminate_treaty` | ui | Treaty details → Manage → Terminate treaty → Confirm | [`treaty_management_ui.py:159`](../modules/sp2/treaty_management_ui.py#L159) |
| `SP2DiplomaticAction.withdraw_sponsorship` | ui | Treaty details → withdraw sponsorship | [`politics_ui_diplomacy.py:595`](../modules/sp2/politics_ui_diplomacy.py#L595) |
| `SP2MilitaryAction.accept_foreign_orders` | ui | Unit production → accept foreign orders | [`military_ui_units.py:898`](../modules/sp2/military_ui_units.py#L898) |
| `SP2MilitaryAction.assign_missile_sub` | ui | Unit list → Orders → select missile → assign or remove carrier | [`military_ui_group_controls.py:99`](../modules/sp2/military_ui_group_controls.py#L99) |
| `SP2MilitaryAction.battle_strategy` | ui | Battle strategy, posture or Retreat | [`battle_window.py:457`](../modules/sp2/battle_window.py#L457) |
| `SP2MilitaryAction.bombard_region` | ui | Map Bombard region | [`map_bombardment.py:57`](../modules/sp2/map_bombardment.py#L57) |
| `SP2MilitaryAction.build_units` | ui | Unit production → build | [`military_ui_units.py:977`](../modules/sp2/military_ui_units.py#L977) |
| `SP2MilitaryAction.buy_used_unit` | ui | Used unit market → buy | [`military_ui_units.py:676`](../modules/sp2/military_ui_units.py#L676) |
| `SP2MilitaryAction.cancel_deployment` | ui | Unit list → Orders → Cancel deployment | [`military_ui_group_controls.py:42`](../modules/sp2/military_ui_group_controls.py#L42) |
| `SP2MilitaryAction.cancel_move` | ui | Unit list → Orders → Cancel movement | [`military_ui_group_controls.py:41`](../modules/sp2/military_ui_group_controls.py#L41) |
| `SP2MilitaryAction.cancel_production` | ui | Production queue priority selector, including Cancel | [`production_queue.py:44`](../modules/sp2/production_queue.py#L44) |
| `SP2MilitaryAction.create_design` | ui | Design confirmation | [`design_editor.py:127`](../modules/sp2/design_editor.py#L127) |
| `SP2MilitaryAction.declare_war` | ui | Treaty Details response, sponsor or proposal confirmation | [`politics_ui_diplomacy.py:1024`](../modules/sp2/politics_ui_diplomacy.py#L1024) |
| `SP2MilitaryAction.deploy_at` | ui | Reserves → deploy on map | [`military_ui_units.py:237`](../modules/sp2/military_ui_units.py#L237) |
| `SP2MilitaryAction.deploy_capital` | ui | Reserves → deploy to capital | [`military_ui_units.py:464`](../modules/sp2/military_ui_units.py#L464) |
| `SP2MilitaryAction.disband_unit` | ui | Unit list → disband | [`military_ui_units.py:351`](../modules/sp2/military_ui_units.py#L351) |
| `SP2MilitaryAction.fortify_group` | ui | Map group movement or Change status | [`map_groups.py:206`](../modules/sp2/map_groups.py#L206) |
| `SP2MilitaryAction.join_attackers` | ui | War List → join attackers | [`military_panels.py:662`](../modules/sp2/military_panels.py#L662) |
| `SP2MilitaryAction.join_defenders` | ui | War List → join defenders | [`military_panels.py:662`](../modules/sp2/military_panels.py#L662) |
| `SP2MilitaryAction.launch_nuke` | ui | Strategic launch confirmation | [`strategic_dialogs.py:463`](../modules/sp2/strategic_dialogs.py#L463) |
| `SP2MilitaryAction.mobilize_reserve` | unsupported | Rejected before reaching the domain handler | [`interactive.py:209`](../modules/sp2/interactive.py#L209) |
| `SP2MilitaryAction.move_unit_group` | ui | Map group movement or Change status | [`map_groups.py:256`](../modules/sp2/map_groups.py#L256) |
| `SP2MilitaryAction.offer_peace` | ui | War List → request peace | [`military_panels.py:686`](../modules/sp2/military_panels.py#L686) |
| `SP2MilitaryAction.one_click_invade` | ui | War proposal → Dispatch land groups → Invade | [`politics_ui_diplomacy.py:1024`](../modules/sp2/politics_ui_diplomacy.py#L1024) |
| `SP2MilitaryAction.park_group` | ui | Map group movement or Change status | [`map_groups.py:206`](../modules/sp2/map_groups.py#L206) |
| `SP2MilitaryAction.production_priority` | ui | Production queue priority selector, including Cancel | [`production_queue.py:44`](../modules/sp2/production_queue.py#L44) |
| `SP2MilitaryAction.ready_group` | ui | Map group movement or Change status | [`map_groups.py:206`](../modules/sp2/map_groups.py#L206) |
| `SP2MilitaryAction.refuse_foreign_orders` | ui | Unit production → refuse foreign orders | [`military_ui_units.py:898`](../modules/sp2/military_ui_units.py#L898) |
| `SP2MilitaryAction.retreat_group` | unsupported | Rejected before reaching the domain handler | [`interactive.py:209`](../modules/sp2/interactive.py#L209) |
| `SP2MilitaryAction.sell_unit` | ui | Unit list → sell | [`military_ui_units.py:345`](../modules/sp2/military_ui_units.py#L345) |
| `SP2MilitaryAction.split_group` | ui | Map Split dialog | [`group_split.py:239`](../modules/sp2/group_split.py#L239) |
| `SP2MilitaryAction.split_units` | ui | Reserves → select a single stack → Split off half | [`military_ui_units.py:471`](../modules/sp2/military_ui_units.py#L471) |
| `SP2MilitaryAction.start_amds` | ui | Strategic weapons research controls | [`pillars.py:230`](../modules/sp2/pillars.py#L230) |
| `SP2MilitaryAction.start_nuclear_research` | ui | Strategic weapons research controls | [`pillars.py:230`](../modules/sp2/pillars.py#L230) |
| `SP2MilitaryAction.train_unit` | ui | Unit list or reserves → train | [`military_ui_units.py:309`](../modules/sp2/military_ui_units.py#L309) |
| `SP2MilitaryAction.withdraw_peace` | ui | War List → withdraw peace offer | [`military_panels.py:686`](../modules/sp2/military_panels.py#L686) |
| `TradeAction.accept` | ui | Trade → accept offer | [`economy_details.py:730`](../modules/sp2/economy_details.py#L730) |
| `TradeAction.propose` | ui | Trade → send offer | [`economy_details.py:730`](../modules/sp2/economy_details.py#L730) |
| `TradeAction.reject` | ui | Trade → reject offer | [`economy_details.py:730`](../modules/sp2/economy_details.py#L730) |
| `TradeAction.withdraw` | ui | Trade → withdraw offer | [`economy_details.py:730`](../modules/sp2/economy_details.py#L730) |

Two tags remain outside player dispatch by design.

- [mobilize_reserve](../modules/sp2/reserve_planner.py#L143) requires a scheduled foreign administration. Human players choose a deployment site on the map or use Deploy to capital.
- [retreat_group](../modules/sp2/systems/sp2_combat.py#L930) is a compatibility handler for abstract fixtures without tactical positions or a map graph. Use Retreat in Battle Overview to send the battle strategy.

Foreign management remains available through the paused clock and at setup.
