# Authored interface inventory

## Block 14 Free Play access

The native setup screen filters the active roster and offers an explicit AI
choice for new sessions. The existing hourglass popup on `Main_Bar/btnTime`
offers the matching `ManageForeignCountries` action on pause. Both routes
keep the human principal separate from foreign controllers and player advisers.
The server confirms roster changes. A restored session uses its saved choices.

The [command audit](free_play_command_audit.md) identifies missing bindings
and rejected operations. The [control audit](free_play_control_audit.md)
covers the 36 panels and both shared gameplay surfaces. The
[native checks](capability_verification_matrix.md#141-native-free-play-setup)
cover launch, changing management and restoring a checkpoint.

## Block 13 presentation

| Surface | What changed | Remaining coverage |
| --- | --- | --- |
| Political and geographic maps | Clock-driven shading and procedural clouds. Statistical maps keep their own palette. | No new city lights, projectile effects or planar view. |
| Battle window | The tactical strip and its front line ease between server positions over 350 ms. Roster value, scene controls and commands use the latest confirmed data. | The formations in the main scene still use fixed anchors. 3D previews, full combat animation and movies remain open. |
| UI language | English, Ukrainian, German, French, Spanish and Italian for the system strip, main HUD labels, map menus and keys, Objectives and selected inspector, advisor, settings, battle and log controls. | Startup, detailed management screens, dynamic feedback and some help and tooltips still contain English. |
| Geographic names | Local string tables supply country and region names by ID for four languages. Ukrainian uses country translations and keeps session region names. Resource names follow UI language. | Coverage depends on the installed tables and region IDs. The server and save format keep their existing labels. |

[Verification and reproduction](capability_verification_matrix.md#block-13-verification)

## Block 11 Free Play changes

| Surface | Interaction and source | Verification boundary |
| --- | --- | --- |
| Objectives_Window | Description reads the player's latest available observations from `sp2_player_history`. The comparison covers up to 30 elapsed days. Rate changes use percentage points. Null fields and future observations are omitted. | Free Play has no scenario deadline. No objectives are synthesized. |
| Unit_Design_New and Unit_New_Design | Two successive catalog selections compare unit costs. The detail area shows the unit type and inventory for the inspected country. The editor reports configured attributes and is gated to the player's own country. | Catalog interaction verified with native input. No model preview. |
| Battle_Window | Ambiguous local contacts open a compact list keyed by arena ID. A pending `battle_strategy` ticket blocks duplicate orders in that battle. The title shows status and a rejection opens the server reason. | Synthetic participant selection and command tests. Foreign observation remains read-only. |
| Advisor_Settings_Window | `AdvisorSettingsAction` and `AdvisorPlanDecisionAction` track independent receipts. A rejected settings draft can be retried. Recommendations show three per page. | Native confirmation and manual modes, synthetic rejection and pagination checks. |
| Context menu and Inspector | Territory and home shortcuts request a camera focus only. Home prefers a capital and falls back to a valid owned position. An unavailable position disables centering. | Changing focus must preserve the current target and authority. |
| Console, clock and saves | The map opens a player-filtered command log. Select a row for the full result or switch between recent, rejected and table views. Clock and save failures show the server message or code. | The log is read-only. Pending changes wait for an executed or rejected receipt matching the request. |

## Free Play bindings

New UI bindings must identify the installed `dialogs.gml` object and the
SDK action. The context submenu is built in SDK code. It has no standalone
panel. Earlier entries below describe existing implementations and outstanding
work. A template match alone does not verify a workflow.

| Surface | Reference | Bound behavior |
| --- | --- | --- |
| Mail_Window, Covert_Actions_Mission_Outcome_Attacked and Event_Log | SDK 1.5.7 sp2_military_event_handler.cpp lines 77–178, sp2_covert_actions_mission_outcome_attacked.cpp lines 36–205 and sp2_data_control_layer.cpp client lines 1380–1419 | [Mission mail and news](history/free_play_readiness.md#mission-mail-and-news) uses the original recipient dialog, including btnExit. Ready letters open a selected cell. Public reports support category filtering and location navigation. |
| Crowded unit flags | SDK 1.5.7 `sp2_background_earth.cpp` lines 3758–3774, 4958–4982 and 6477–6529 | SDK picking scans visible rectangles in reverse draw order. Right-click on an already selected player group uses its military menu. The 1280×720 RELIEF_REGION capture shows overlapping flags at overview zoom. After two restores each of groups 5–7 at region 71 was individually picked at three camera distances. In the day-37 relief fixture, the same check selected groups 617, 682 and 684 from opposing sides. Counters can still overlap at overview zoom. |
| Battles on the globe | SDK `sp2_background_earth.cpp` lines 1736, 3776–3792, 4179–4195 and 6813–6904. `sp2_data_control_layer.cpp` (client) lines 835–875. `Battle_Window` and `Battle_Info_Window`. | Left-click a contact or label. Flags take priority. The player sees the participant window or the read-only observer window. The existing MIL path is still available to participants. Use the saved point of first contact, estimating only when it is unavailable. |
| Battle observer counts | SDK `sp2_battle_info_window.cpp` lines 106–190 and `sp2_arena_info.h` lines 100–110. `frmInner/frmInner/frmBattleInfo`, `lstCountriesA`, `lstCountriesB` and the I/G/A/N fields. | Bound to current formation quantities with 40 verified template paths. A represents defenders and B attackers. Incomplete rosters show dashes. These fields differ from the casualties in `Battle_Summary_Window`. |
| Selected group actions | SDK 101101 and 102094, `Split_Group_Window`, `Unit_Split_Window`, `lstUnitSplitItem` | Deselect clears markers and closes the list. Split equally or transfer a quantity between the two original lists. The row uses numeric training levels in place of the original images. No standalone launcher entry. |
| Selected group context menu | SDK `sp2_background_earth.cpp` lines 327–359, 3833–3840 and 8355–8389, Change status 101100 and items 101105–101107 | Park, Ready or Fortify eligible groups. A selected marker over another territory suppresses that territory's actions. Other selected groups can merge into the target. |
| Country_Information_Window | `frmInner/frmPopulation`, SDK sp2_country_information_window.cpp lines 173–188 and 306–320 | Three cohorts with shares, total, birth and death rates as percentages to one decimal. No party button in the title. |
| Internal_Laws groups and laws | Installed `dialogs.gml` rows `lstInternalLawsGroups` and `lstInternalLawsLawsItem`, SDK `sp2_internal_laws_window.cpp` lines 90–139, 156–180 and 567–742 | Use the row's `cboStatus` for languages, religions, laws and opposition parties. The incumbent is read-only. Returning to the saved choice removes its draft. Group counts and full names use the label tooltip. |
| Internal_Laws party list | `frmInner/frmOrganizations/lstOrganization`, SDK sp2_internal_laws_window.cpp lines 92 and 695–742, server sp2_politic_event_handler.cpp lines 133–146 | Party name, share and legal status. Incumbency overrides the display status. Single-party democracy displays only in-power type 9 entries. Selecting that row cannot change its status. |
| Budget_Window | `frmIncome/btnPersonalIncomeTax`, `frmExpenses/frmMeter*`, `frmTitle/btnApply`, SDK sp2_budget_window.cpp lines 99–115 and 262–329 | Ten allocation meters and six navigation buttons. Tax opens Economic Health. Save through the system bar or F3. |
| Economic_Health_Window | `frmGdp/frmTax`, `frmInflation/frmInterest`, `frmTitle/btnApply`, `frmTitle/btnExit`, SDK sp2_economic_health_window.cpp lines 83–121 and 312–315 | Edit either rate or both. Each click changes one tenth of a percentage point. The title buttons use inherited anchors. No extra details menu. |
| Internal_Laws | `frmInner/frmHumanMigration/cboImmigrationStatus`, `cboEmigrationStatus`, `frmTitle/btnApply` and sp2_internal_laws_window.cpp lines 94–95, 206–247, 752–773 and 854–855 | Edit both borders in the laws draft. The legacy MIGRATION registry key uses this same template. No separate migration window. |
| Treaties_Window and Treaty_Details_Window | `btnNew`, `frmMain/cboType`, `edtName`, `togOpen`, `frmModify/btnModify`, `frmModify/btnRefuse`, `btnConfirm`, `btnCancel`, `frmConditions` and `frmEligibleCountries`. SDK sp2_treaties_window.cpp lines 140–178, sp2_treaties_detailed_window.cpp lines 51–82, 147–240, 339–417, 829–896, 1000–1265, 2102–2219 and 2351–2385 | New opens the details template with only the player on A and no type. Modify opens Add_Remove_Window. Military access and bilateral declarations limit each side to one. Alliance locks the war condition. The [foreign alliance check](history/free_play_readiness.md#foreign-alliance-check) opened Mail and Treaty Details, then exercised Accept, Leave and Reject across reloads. The [description and membership check](history/free_play_readiness.md#treaty-text-and-membership) covers scrollable text and the two GML rows. The [pressure check](history/free_play_readiness.md#treaty-eligibility-and-pressure) covers the five-country grid, sponsor rows and withdrawal after reload. No automatic choice of another country. |
| Unit_Buy_Used_Window | `frmBorder/frmInner/frmDesignList/lstUnits`, `cboUnitType` and `btnBuy`. SDK sp2_used_unit_window.cpp lines 58–71 and 144–289 | Filter by available unit type after excluding hostile and embargoing sellers. List quantity and design. Place the seller in `edtUnitName` below the list. The server checks stale purchases again. |
| Earth context menu | SDK 1.5.7 Client/Source/sp2_background_earth.cpp lines 367–419 and 3955–4012 | Thematic Maps (101135) offers Geographic, Empire, Political Control, Diplomatic Relations, Political Strength, Government Stability, Government Approval, Population, Population Density, Economic Strength, GDP, GDP Growth, Resource Balance, Human Development, Military Strength and estimated Nuclear Strength (101117) when their inputs exist. |
| Resource Production (by region) | Thematic Maps → 101136, SDK resource IDs 100359–100385 and legend prefix 101477 | Nested menu of 27 resources in SDK order. Selecting a row colors regions by controlled output and ranks countries by the national supply snapshot. No additional window. |
| Economic events | Event_Log/frmInner/lstEvents, lstEventLogItem, frmCountrySmall, togFilterEconomic and btnGoto. SDK sp2_event_log_window.cpp lines 118–160. | Titleless 488 × 199 window and 432 × 16 rows. Public events retain a stable selection key and a region. Goto changes the camera. No additional controls. |
| System_Bar_Window and Save_Game_Window | `btnF3`, `frmSave/edtSaveName`, `btnSaveGame`. SDK sp2_client.cpp lines 351–361 and sp2_save_game_window.cpp lines 43–88 | Clicking Save opens the shared name picker. Confirm overwrite before submitting a named save. The F3 keyboard shortcut keeps the quick slot. |
| System_Bar_Window and Load_Saved_Game | `btnF4`, `frmInner/frmList/lstGames` and `frmInner/btnLoadGame`. SDK sp2_system_bar_window.cpp lines 63–93 and sp2_client.cpp lines 363–372 | F4 toggles the existing profile load dialog in single-player play. The host checks availability again at submission. F3 retains the existing quick save shortcut. |
| Thematic_Map_Legend | `txtTitle`, `frmLegend/picGradient`, `lstCountries`, `lstThematicLegendItem` and sp2_thematic_map_legend_window.cpp lines 519–532 | Ranked country list, flag, code and observed relations to the inspected country. Selecting a row inspects and focuses it. Political Control hides the legend. |
| History_Window | `cboDisplay`, `frmInner/frmHistory/frmGraph/Container`, sp2_history_window.cpp lines 38–109 and sp2_data_access_layer.cpp lines 1253–1276 | Population is the default. Show available player indicators from the last 730 daily observations. The graph uses up to 300 samples. The SDK hides Apply, Lock and the four range buttons. |
| Mail_Window and Event_Log | `frmInner/lstMail`, `lstMailItem` and `frmInner/lstEvents`. SDK sp2_mail_window.cpp lines 86–116, sp2_treaty_event_handler.cpp lines 32–43 and sp2_data_control_layer.cpp lines 1286–1295. | Each message uses txtMail, btnView and btnDelete. Viewing a treaty opens its details. [Incoming trade offers](history/free_play_readiness.md#incoming-cash-proposals) open Trade_Detailed_Window by offer ID. Other receipts open Generic_Message_Window. A native Quick Treaty check followed the weapon trade proposal from the globe (SDK sp2_background_earth.cpp lines 8087–8094) to Spain’s refusal, including the agreement name and reason. Delete and Delete All dismiss mail locally. |
| Advisor_Settings_Window | `frmInner/frmSettings` and sp2_advisor_settings_window.cpp lines 43–51 | The original three-domain adviser settings remain disabled. These controls do not administer foreign countries. |
| Unit_List_Window_New | `frmInner/frmList`, `cboUnitType`, `frmUnitListItem`, SDK sp2_unit_list_window_new.cpp lines 31–108, 140–214 and 1417–1484 | View units list (101103) scopes the window to a group. Country routes use the full roster. Eight sortable columns, positions, unit type filter, equipment drilldown, sale, confirmed group training and disband. Ctrl-click toggles rows. Double-click a friendly marker to open its roster. [Native scrolling and sale markers](history/free_play_readiness.md#scrolling-the-unit-list). |
| Unit_Ground_Deployment_Window | `frmInner/tabGroups`, `lstDeploy`, `lstUnitDeployItem`, SDK sp2_unit_ground_deployment_window.cpp 204–249 and 300–391 | Ctrl selection, quantity, grade, course progress and eligible orders. Tab changes clear the selection. |
| Generic_Question_Window | `lblMessage`, `btnOk`, `btnCancel`, SDK sp2_data_control_layer.cpp 2108–2178 | Both rosters use this installed question for the training price and maximum duration. No launcher entry. |
| Globe and earth context menu | sp2_background_earth.cpp lines 3851–3895, 4111–4165, 4770–4783 and 8159–8199 | Shift adds, Ctrl toggles. Move (101126) issued two orders. Merge (101128) routed group 7 to 6 and transferred nine records on arrival. Attack (101127) targets a visible opposing land group or fleet. Fleet Move and drag reached distinct destinations. Server-side fleet merge passed. Native fleet Attack reached Battle_Window and Retreat. Bombard region (102095, lines 7966–7971 and 8777–8794) sent fleet 1619 to region 1338. [Native and installed checks](history/free_play_readiness.md#fleet-check) cover the receipt, arrival and subsequent regional change. The three-level thematic production menu opened without issuing an order. |
| Globe drag gestures | SDK 1.5.7 `sp2_background_earth.cpp` lines 4092–4105, 4302–4351, 4710–4750, 4770–4880 and 8676–8690. Client `sp2_data_control_layer.cpp` lines 639–654 | Right drag rotates. Left drag selects player flag centers or moves the selected groups. Shift adds, Ctrl toggles, Alt frames a region. Right press cancels. Default drops into a neutral region open the existing confirmation window. |
| Unit_Attack_Confirm_Window | SDK sp2_unit_attack_confirm_window.cpp lines 40–96 and sp2_data_control_layer.cpp lines 639–654 | A neutral Move shows the controller. btnNo cancels locally. btnYes reached a server receipt and subsequent combat. All ten paths matched local GML. | |
| Foreign territory menu | sp2_background_earth.cpp lines 3910–3952, 7959–7964 and 8752–8769, sp2_treaties_detailed_window.cpp lines 731–812 | Relations (101663) and Quick Treaty (101664) use the existing Relations_Window and Treaty_Details_Window. Eight shared-side drafts including Alliance (earth lines 8696–8706), two embargoes and requests for military access (100596, earth lines 8731–8744) and economic aid with the player on B. Request war uses an explicit declaration in the same editor. Request debt relief places the player on B, Assume foreign debt on A (earth lines 3931, 3944, 7991–7995 and 8116–8123, details lines 798–808). Military withdrawal (earth lines 3939 and 8071–8075) requests the selected visitor on B from the player on A. Type 18 (earth lines 8707–8727) declares annexation for eligible occupied regions after confirmation. Type 19 uses the controller on A and owner on B. Request liberation is the only Quick Treaty action on occupied home territory. No automatic submission. |

Run `python tests/audit_ui_layouts.py` with both repositories on PYTHONPATH to
verify the local templates and row definitions. Keep the GML and generated
artifacts outside this repository.

From setup, `setup.country.<id>` and `setup.new_game` open a paused sandbox.
Use Main_Bar/btnTime (`hud.clock`) to open `hud.clock.menu`. Select
`clock.speed.1` to `clock.speed.5` or `clock.toggle`. Verify the matching
ActionSetGameSpeed or ActionSetPaused receipt before checking the speed,
pending minutes and committed day in the next snapshot. F3 saves and F10
returns to setup. Reloading quick must restore the player and clock on pause.

Main_Bar starts at the flag with 12 logical pixels of left padding and 10 above. The
centered dock occupies 513 × 75 logical pixels, including the ticker. POL, MIL,
ECO and DEM use the single ToggleBar at lower left when it fits. Under
`hud.panel.pol`, `hud.panel.mil` and `hud.panel.eco`, the original segmented
meters show approval, ready or fortified unit share and economic health.
Hover for the inspected country's reading or an unavailable-data message.
Narrow viewports retain the existing compact placement above the panels.

OpenPower's `src/client/ui/layouts/game_panel_registry.py` at 8461f8a8 contains 36 registered panels.
These are port sources. Never import their private client classes from a module.
Keep the original component hierarchy, typography, semantic IDs, input handling,
dirty-close logic and callback destinations. Bind one panel at a time to snapshot
queries and authorized commands. OpenPower-Base stays outside this process.

The table records literal template references in each implementation file and
literal open_panel destinations in each factory. A dash means manual inspection
is needed. Dynamic callbacks, embedded dialogs, setup screens, overlays and HUD
widgets require separate review. An existing template does not imply working gameplay.
Compare locally with dialogs.gml, then verify callbacks in the original client.

## POL interaction traces, 2026-12-19

Use a fresh paused country 1 session. The POL source is
`src/client/ui/panels/politics_panel.py`. Its two destinations are
`politics/constitutional_form_panel.py` and `politics/internal_laws_panel.py`
under the same directory. SP2 binds these in `pillars.py` and
`politics_panels.py`. Paths below are relative to the named GML template.
Reproduce with `tests/native_client_smoke.py`, `test_internal_laws.py`
and `test_politics_panels.py`. Set `OPENPOWER_POLICY_DIRTY_APPLY=1`
to submit via close, otherwise use the title Apply button. Both runs reopen
or retain the panel for Discard. A bridge acknowledgement proves input only.

| Condition and source | Input and expected result | Evidence and remaining limit |
| --- | --- | --- |
| HUD → Politic_Window | Click `hud.panel.pol`, then `politics.open_constitution` at `frmConstitutionalForm/btnMoreConstitutionalForm` | Constitutional_Form opens over POL. Navigation sends no order. |
| Owner, Constitutional_Form | Click `constitutional_form.martial_law` at `frmInner/btnDeclareMartialLaw`, then `constitutional_form.apply` at `frmTitle/btnApply` | Native DomesticAction executed, martial law true. Fixture checks the stability delta and simultaneous capital relocation. Government and override remain disabled. |
| Dirty Constitutional_Form | Toggle again, click `constitutional_form.panel.close`, then `constitutional_form.close.discard` or `.apply` | Discard returns to POL without a new receipt or country change. Apply waits for the matching receipt. Fixture rejection retains the draft for retry. |
| POL → Internal_Laws | Click `politics.open_laws` at `frmIdeology/btnInternalLaws` | Internal_Laws opens. No receipt expected. |
| Owner, Internal_Laws | Select Prohibited at `laws.value.women_suffrage` and Official at `identity.1.language.2.status`, then click `laws.apply` at `frmTitle/btnApply`. | One native InternalLawsAction executed. Flag 2 is false and official languages include 2. Party regime changes remain incomplete. |
| Dirty Internal_Laws | Change suffrage, click `laws.panel.close` and choose `laws.close.discard` or `.apply` in the shared confirmation | Discard returns to POL with unchanged tables and no receipt. Apply waits for acknowledgement. Fixture rejection keeps law and group drafts together. |
| Either panel, foreign or unavailable country | Select target 2 or remove the owner's row in a fixture, then attempt Apply or close | No owner command. A target change discards local edits. Missing martial law or stability blocks that transition. Older saves can submit one supported domestic edit at a time. |

## Registered windows

The original dialogs.gml file has 220 top-level objects including reusable controls. All 92
compiled window template names occur there. The counts are not a completion percentage.

| ID | Engine implementation | Template candidates | Direct panel links | SP2 | Remaining parity checks or blockers |
| --- | --- | --- | --- | --- | --- |
| POL | `src/client/ui/panels/politics_panel.py` | Politic_Window | CONSTITUTIONAL_FORM, INTERNAL_LAWS, TREATIES | Government, domestic laws and treaty links. Pressure uses the saved float decoded in `sp2_importer/country_save_decoder.py`, with N/A for missing data. | Country-specific visibility and historical pressure sources |
| MIL | `src/client/ui/panels/military_panel.py` | Military_Window | COVERT_OPS, STRATEGIC_WARFARE, UNIT_LIST, UNIT_MARKET, UNIT_PRODUCTION, UNIT_RESEARCH, UNIT_RESERVES, WAR_LIST | Branch totals and military launchers. `btnConventionalForcesMore` opens the complete player unit list. `btnDeploy` opens reserves at its authored position. | SDK `sp2_military_window.cpp` lines 148–158 and 260–268. Verify remaining launcher restrictions and research transitions. |
| ECO | `src/client/ui/panels/economy_panel.py` | Economic_Window | BUDGET, ECONOMIC_HEALTH, RESOURCES, TRADE | Accounts and four detail links | Missing-value semantics for stock projections |
| DEM | `src/client/ui/panels/demographics_panel.py` | - | BUDGET, INTERNAL_LAWS | Complete regional cohort counts, HDI, birth and death rates and effective net migration | Confirm exact boundaries of age buckets against legacy data |
| MIGRATION | `src/client/ui/panels/migration_panel.py` | Internal_Laws | - | Compatibility key for the existing laws view | No separate GML dialog |
| POLITICAL_OVERVIEW | `src/client/ui/panels/politics/political_overview_panel.py` | - | - | Current-regime parties, leader, recorded capital, election date, martial law, pressure, nine laws and links to both policy panels | Election risk, crisis, overrides and historical results unavailable |
| CONSTITUTIONAL_FORM | `src/client/ui/panels/politics/constitutional_form_panel.py` | Constitutional_Form | - | Election date, martial law and controlled capital changes | Government transition and override |
| INTERNAL_LAWS | `src/client/ui/panels/politics/internal_laws_panel.py` | Internal_Laws | POLITICAL_OVERVIEW | Nine laws, group names, shares, language and religion changes and border policy | Full party regime effects and anarchy thresholds |
| TREATIES | `src/client/ui/panels/politics/treaties_panel.py` | Treaties_Window, Treaty_Details_Window | NEW_TREATY | Membership, admission checks, withdrawal, responses and pressure sponsorship | Pressure history, flag grid and full clauses |
| RELATIONS | `src/client/ui/panels/politics/relations_panel.py` | Relations_Window | - | Country comparison and 20 weekly observations in UIGraph | Imported last-ID pairs start with no observations |
| NEW_TREATY | `src/client/ui/panels/politics/treaty_editor_panel.py` | Treaty_Details_Window, Add_Remove_Window | - | Creation mode, 17 types, six conditions, privacy | Single-sided lists use the original left-hand rectangle. SDK width expansion and full descriptions remain open. |
| UNIT_LIST | `src/client/ui/panels/military/unit_list_panel.py` | Unit_List_Window_New, Unit_Movement_Denial | - | Filter, design drilldown, training, sale, disband, globe split and merge, movement denial | Partial splits with assigned missiles. btnMerge belongs to the legacy list only |
| UNIT_RESERVES | `src/client/ui/panels/military/unit_reserves_panel.py` | Unit_Ground_Deployment_Window | - | Category tabs, counts, designs, Ctrl selection, group training, progress and deployment to capital or by map drag, including ships and [strategic inventory transfer](history/free_play_readiness.md#strategic-reserve-delivery) | Exact coastal eligibility, category and rank artwork |
| UNIT_PRODUCTION | `src/client/ui/panels/military/unit_production_panel.py` | Unit_Production_Window | - | Domestic and foreign builders, acceptance toggle, supplier designs, quote, ETA, speed, available domestic capacity in txtValue and frmCapacity, row priority, hold, cancellation, shipped quantity, setup progress and remaining days including competing orders | Recheck forecasts as capacity changes and for fractional settlement intervals |
| UNIT_RESEARCH | `src/client/ui/panels/military/unit_research_panel.py` | Unit_Research_Window | - | Technology, progress and funding tabs, branch and characteristic allocations | Project progression and completion |
| UNIT_DESIGN | `src/client/ui/panels/military/unit_design_panel.py` | Unit_Design_New, Unit_New_Design | - | Category, statistics, inventory, price comparison, named designs, research limits and handoff to production | 3D preview, visual parts and textures |
| UNIT_MARKET | `src/client/ui/panels/military/unit_market_panel.py` | Unit_Buy_Used_Window | - | Live v7 listings by type, prices, quantity, withdrawal and a native M113 purchase | Model preview and simultaneous buyers |
| COVERT_OPS | `src/client/ui/panels/military/covert_ops_panel.py` | Covert_Actions_Window | - | Ctrl-selection, group destination and status, [four starting grades](spec/05_military_and_covert.md#initial-cell-training), training, retirement, prepare, cancel, execute, ready mail links and individual outcomes | Shift ranges, original timer comparison, government replacement |
| WAR_LIST | `src/client/ui/panels/military/war_list_panel.py` | War_List_Window | - | `modules/sp2/military_panels.py` binds `frmInner/frmWarDetails`, `btnJoin`, `togPeace`, `togWar` and side B controls. Participants, principal positions, joining either side and mutual peace verified. | Both Join choices checked on the same reloaded fixture. Scheduled foreign offers and player confirmation verified separately. A [native declaration check](history/free_play_readiness.md#foreign-declaration-check) confirmed one defensive reply across three concurrent wars. Check other coalition compositions. |
| BATTLE_OVERVIEW | `src/client/ui/panels/military/battle_overview_panel.py` | Battle_Window | - | Contact picker, order feedback, flags, relative value meter, live formations at installed coordinates, position strip, strategy, manual posture, withdrawal and a 39-path result window | SDK sp2_battle_overview_window.cpp lines 273–349, 811–845 and 967–1093. Fixed scene anchors and an animated tactical strip. Battle_Summary_Window presents the result and I/G/A/N losses on exit. Full animation, climate overrides, tactical selection and flag rows remain open. |
| STRATEGIC_WARFARE | `src/client/ui/panels/military/strategic_warfare_panel.py` | Strategic_Warfare | - | Inventory after production, deployment and restore, country, location, multiple and missile dialogs | Readiness and launch confirmation unavailable |
| INSPECTOR | `src/client/ui/panels/region_inspector.py` | - | - | Region name, political owner, military control, original owner and camera focus. Navigate only to a unique political owner. | No occupation duration, recognition, resistance or garrison inferred |
| COUNTRY_MORE_INFO | `src/client/ui/panels/country_more_info.py` | Country_Information_Window | - | Silhouette, population, HDI, land use, climate and demographic rates | Historical coverage and long-text scrolling |
| DATA_INSPECTOR | `src/client/ui/panels/data_insp_panel.py` | - | - | Column paging, literal search across pages, stable ascending and descending scalar sort, clock and dataclass fields | Header-based multi-column sorting and typed value colors |
| RESOURCES | `src/client/ui/panels/resources_panel.py` | Resources_Window, Increase_Production_Window | - | Six sector trees, world availability, market shares, live Desired versus last Actual, atomic policy drafts and five production increments using the shared OpenPower cost estimate | The two stock market picture boxes use one static BYOD illustration. Price verification remains open. |
| BUDGET | `src/client/ui/panels/budget_panel.py` | Budget_Window | COVERT_OPS, ECONOMIC_HEALTH, RESOURCES, TREATIES, UNIT_LIST | Ten allocations, dirty close and six SDK navigation controls | Check held interaction and projected expenses |
| ECONOMIC_HEALTH | `src/client/ui/panels/economic_health_panel.py` | Economic_Health_Window | - | GDP, population, inflation, tax and interest drafts with one title Apply | Check held stepping. No wage or financing controls in this template |
| TRADE | `src/client/ui/panels/trade_panel.py` | Trade_Detailed_Window, Trade_Window | - | [Exact cash entry, selection, review and withdrawal](history/free_play_readiness.md#bilateral-cash-entry-and-review) through lstTradeSmallItem and the trade ledger. [Region selection, offer, acceptance and reload](history/free_play_readiness.md#regional-trade-and-continuation). [Technology selection and exchange](history/free_play_readiness.md#technology-trade-and-continuation) | Exact technology valuation and held-button acceleration |
| MAIL | `src/client/ui/panels/service/mail_panel.py` | Mail_Window, Generic_Message_Window | TREATIES | Titleless list, lstMailItem View and Delete, Delete All, receipt detail, invitation link, incoming declarations and war position notices | Additional dispatch sources and grouping repeated refusals |
| NEWS_LOG | `src/client/ui/panels/service/news_panel.py` | Event_Log | - | Four filters and btnGoto for regional economic events, military loss or recovery, foreign elections, martial law, capital moves, declarations and ceasefires. Native Ipiros withdrawal verified both flags and dates. Region 1090 recovery verified a controller distinct from the winner, camera coordinates and unchanged selection. | [Native checks](history/free_play_readiness.md#public-news-check) covered the military and political filters and both capital targets. Other event categories remain open. Long receipt text can truncate at 720p. |
| HISTORY | `src/client/ui/panels/service/history_panel.py` | History_Window | - | Indicator selection and chart of daily player observations | Additional SDK series require verified inputs |
| OBJECTIVES | `src/client/ui/panels/service/objectives_panel.py` | Objectives_Window | - | Free Play status and changes over up to 30 days | No authored scenario goal source |
| ADVISOR_SETTINGS | `src/client/ui/panels/service/advisor_settings_panel.py` | Advisor_Settings_Window | - | Three delegation modes, paged decisions and server confirmations | Native multi-page input remains to be verified |
| CONSOLE | `src/client/ui/panels/service/console_panel.py` | - | - | Local command results, rejection filter and snapshot diagnostics | Detailed row selection tested with a synthetic snapshot |
| TOOLTIP_HELP | `src/client/ui/panels/service/tooltip_help_panel.py` | - | - | Two legacy guided tours | SDK sp2_system_bar_window.cpp lines 116–124 forwards F1 and shows tooltip text. An F1 link to Tutorial_Window is unverified. |
| SETTINGS | `src/client/ui/panels/service/settings_panel.py` | Options_Window | - | Local display name, AI aggressiveness, staged autosave, display and language choices | `modules/sp2/service_panels.py` binds `frmInner/tabOptions`, `btnConfirm` and `btnCancel`. SDK sp2_game_options_window.cpp and sp2_data_control_layer.cpp. Native tests cover all three tabs, invalid quick, cancel, close, apply, server receipt and reload. Sound and legacy graphics detail remain incomplete. |

## Additional transition traces

The table above gives the original Python files. These transitions are
Python-authored except for the laws title slot. Follow them in a paused
country 1 session using `tests/native_client_smoke.py`.

| Origin and condition | Input and expected destination | Evidence boundary |
| --- | --- | --- |
| Internal_Laws/frmInner/frmOrganizations/lblTitle | `laws.open_politics` → POLITICAL_OVERVIEW, then `political_overview.form` → CONSTITUTIONAL_FORM | Navigation only. The reverse laws link and missing historical records are fixture checks. |
| DEM, local principal | `demographics.open_migration` → INTERNAL_LAWS. Select `migration.immigration` and `migration.emigration` individually and press `laws.apply`, restoring each before continuing. | Check no mutation before Apply, the InternalLawsAction receipt, both full country and relation tables, and each political report. Fixtures cover null levels, missing policy, pending edits, rejection and retry. |
| Selected territory, map context | Right-click, `map.inspect` → INSPECTOR, `inspector.owner` → COUNTRY_MORE_INFO | Select the political owner, retain player 1, scroll the country picker back to 1. Distinct military owner tested with a fixture. |
| Country information, different inspected country | Change target while the information window is open | Refresh both demographic rates, preserve an unavailable value and clear the previous country's values. No second window or command. |
| DATA_INSPECTOR, table target | `data_inspector.search`, `data_inspector.sort`, `data_inspector.direction`, `data_inspector.columns` | Fixture matches hidden nested values and replaces the source table. Selecting the clock clears the search and sort. |

## Compact visual review

With GNU Unifont at 100%, 125% and 150%, DEM shows both actions and rates.
INTERNAL_LAWS shows status before party name and POLITICAL_OVERVIEW shows
share and power before name. Long names remain horizontally scrollable.
The four indicator percentages fit. Scroll vertically to finish Active Laws.
UNIT_RESEARCH lower labels remain small. Check translated strings separately.

At 1280×720 the research funding tab displayed 261,401,290 for the
Afghan program and 130,700,645 for its 50% ground allocation. The
current projection follows the treasury even when the window is closed.
In Treaty Details the two country lists retain their GML widths. Long
participant names now use the installed three-letter code. The native
development check displayed both PHL active and USA pending without
horizontal scrolling. After adding the affordability check the same
scenario paired Kuwait with the USA. Treaty Details showed the estimated
US share of $119.8 million per year in the original description slot.

At 1123×687 logical pixels (1684×1031 framebuffer) the original TRADE
probe clipped the lower-right amount. The repeated probe shows the
complete $87.7M figure and both item rows. Check MAIL and NEWS_LOG header clearance
and Event_Log row widths at this size. CONSOLE reached below the visible viewport.
Check scrolling and edge placement for BATTLE_OVERVIEW and MIGRATION with
populated data. The launcher moved above the globe at this width. The three
small outlined groups on the lower HUD are segmented meters. Confirm their
legibility at physical display scale. Review of a sparse frame does not
verify off-screen content, linked dialogs or enabled-state behavior.

## Control comparison

Run tests/audit_ui_layouts.py against the local installation first. Then use
tests/audit_panel_controls.py with the JSON path supplied through
OPENPOWER_CONTROL_REPORT during the native sweep. The 36 rows record 26
links, including MAIL to TREATIES through the registry's open_treaty callback.
The audit validates each engine source column and reports missing or duplicate
IDs. A link through a callback, menu or modal requires its own interaction trace. DEM, POLITICAL_OVERVIEW, INSPECTOR,
DATA_INSPECTOR, CONSOLE and TOOLTIP_HELP have no verified direct template
in this audit. SDK sp2_client.cpp lines 318–320 confirms the F9 console
toggle, without specifying a GML window. The old Python registry helps
detect regressions. Only installed GML and SDK evidence establish the
reference controls for future work.

### Six registry entries without direct template evidence

The local file has 220 top-level objects including base classes and row
definitions. The names below are host entry points. Only the following
parts have direct evidence in the installed templates or SDK 1.5.7.

| Entry | Evidence and remaining decision |
| --- | --- |
| DEM | Country_Information_Window contains the population and development fields. Internal_Laws contains the migration controls. No standalone demographics layout has been identified. |
| POLITICAL_OVERVIEW | Politic_Window displays approval, stability, pressure and corruption. Constitutional_Form holds government and election fields. The party list belongs to Internal_Laws. The extra overview shortcut needs separate evidence. |
| INSPECTOR | Region_Control_Change_Window accepts a message and an OK button in sp2_region_control_change_window.cpp lines 35–38 and 69–80. It does not identify an inspector with camera actions. |
| DATA_INSPECTOR | No general table browser identified. Country_Profile_Window selects a suggested country by desired indicators in sp2_country_profile.cpp lines 47–61. |
| CONSOLE | sp2_client.cpp lines 318–320 toggles the console through the client control layer. Its geometry is unverified. |
| TOOLTIP_HELP | sp2_system_bar_window.cpp lines 116–124 sends F1 and shows tooltip text. Tooltip_Window has lblTooltip. Tutorial_Window inherits it. This does not establish an F1 tutorial launcher. |

Party_Selection_Window is a setup selection dialog in
sp2_start_single_player_window.cpp lines 308–313. The similarly named
Political_Parties_Window has confirm and cancel controls too. Neither
establishes a party dialog on the country information title bar.

The two-group mail check uses the installed lstMailItem geometry in
dialogs.gml lines 3688–3783. At 1280×720 the View buttons began at
(817, 318) and (817, 336). The Delete button directly followed View
in each row. Both were 66×18. The remaining message moved up one row
on deletion. Mail_Window binds this row type in frmInner/lstMail
at lines 92952–92976.

The 1280×720 stock sample contained 417 named widget observations across
the windows, including 62 disabled observations. Those counts include labels,
selection rows, conditional permissions and context-dependent controls.
They are neither button counts nor a count of defects. The capture excluded
the HUD and generated paths. A reference literal that is absent from the
sample is an investigation target, not evidence of a broken control.

## Verification and remaining work

Each row names a registered and rendered SP2 view. The final column lists
remaining checks and blockers. Full parity is still open. The native sweep uses
the original registry as a test oracle only. It opens and closes each panel in
isolation and fails on render exceptions. The separate click sequence covers
the four main launchers and selected actions. Neither proves every modal.

1. Compare individual modal transitions, scroll positions, hit areas and semantic
   IDs against the original implementation. Verify dirty drafts when changing targets.
2. Complete read models for detailed histories,
   project progression and conflict detail. Keep unknown fields unavailable.
3. Require explicit validated player endpoints before enabling
   design edits, government replacement, expanded treaty editing or delegation.
4. Complete chat, in-session checkpoint picker, remaining tutorial steps, pause menu and controller
   integration with native regression scenarios. Free Play uses the HUD clock.
5. Retire legacy host paths only after all destinations, including nested dialogs,
   have independently verified parity. Preserve the authored source meanwhile.
