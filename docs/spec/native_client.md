# Native SP2 client slice

Follow the [first-run instructions](../../README.md#before-you-start).
Use the sibling engine's checked-in mods.json and run main.py from
OpenPower-Core. New games require a local server save. By default the
importer reads `MODS/SP2/save/usa_day0.gss`. Use OPENPOWER_SP2_SAVE for
another v7 server save and OPENPOWER_SP2_INSTALL_DIR for a custom installation.
No original data belongs in Git.

The server builds the production world and selects an active numeric country.
Explicit selection precedes OPENPOWER_SP2_COUNTRY_ID, then the lowest active ID.
The default user root is %LOCALAPPDATA%/OpenPower on Windows. Override it with
OPENPOWER_USER_DATA_DIR. Save checkpoint writes sp2/saves/quick beneath this
root. Set OPENPOWER_SP2_RESUME=quick to resume. Explicit slots take precedence.
Restoration requires the same local principal.

Budget starts closed. B toggles it. The 445 × 593 Budget_Window uses
frmTitle/btnApply for allocations. Its frmIncome/btnPersonalIncomeTax
opens Economic_Health_Window. The two rate editors are frmGdp/frmTax
and frmInflation/frmInterest under frmInner. They share the title Apply.
Use the system bar or F3 to save a checkpoint. The installed GML and
SDK sp2_budget_window.cpp lines 262–329 and sp2_economic_health_window.cpp
lines 83–121 and 312–315 define these controls. The extra title menu,
direct budget tax slider and budget save button have been removed.
Apply submits a DomesticAction for one field or one atomic BudgetAction for multiple fields. The principal
must own the selected country. AI identities cannot use the player connection.
Only a successful matching receipt clears an applied draft. Closing a dirty
window can discard it or wait for Apply.

In Economy → Resources, select a producing resource of the player's
country. Apply or discard any outstanding policy edits first.
`btnIncreaseProduction` opens the 340 × 164 `Increase_Production_Window`.
The five original `togIncrease` slots offer 1%, 2%, 5%, 10% and 25%.
The adjacent `txtIncrease` slots mark estimates with a tilde and explain
the [price assumption](03_economy_and_budget.md#player-investment-in-production)
on hover. If multiple toggles are checked, the largest wins as in SDK
`sp2_increase_production_window.cpp:66–86`. Reopening clears the selection.
Closing before Apply is free. A changed output requires a new selection.
The title checkmark dispatches one `ProductionIncreaseAction` and stays
disabled until a matching server receipt. Foreign inspection cannot submit.

The server applies [immediate program effects](03_economy_and_budget.md#funding-decisions)
to approval and relations. The native check edits infrastructure, education,
propaganda and IMF in that order. It inspects the unchanged draft snapshot,
the receipt, approval and the 193 player pairs, then verifies the restored
values through Load Checkpoint. The client has no second copy of these rules.

GML title controls inherit their base geometry. Resolve the right anchor
before testing bounds. Economic_Health_Window is 264 pixels wide and
btnExit resolves from base x=308 to local x=237. In the 1280×720 sweep
its 17 × 17 target appeared at (1167, 94) and Apply at (1147, 94).
The 17 templates with inherited exits beyond the raw width all fit after
anchoring. The native fiscal scenario checks that closing the editor
leaves the original budget accessible.

## In-session settings and autosaves

The globe context menu opens `Options_Window` (462 × 329). Apply commits
the draft, while Cancel and the title-bar close discard it. Profile exposes
the autosave toggle, name, real-minute interval and incremental numbering.
Graphics hosts the existing display and language settings. Legacy graphics
detail remains unavailable. Sound has its own mixer controls.

Under Graphics, use **Language** for module text and resource names and
**Geo names** for the names of countries and regions. Apply saves the choices
in the local profile. A language change leaves the player, map selection,
command identifiers and saved labels intact. English is the default.
Decision `398de6a6` excludes Russian from both selectors and local language
imports. Unsupported settings fall back to English. Current translations
cover the [Block 13 surfaces](../ui_port_inventory.md#block-13-presentation).
Missing local tables or individual names fall back to country translations
where available and otherwise to the current session's labels.

The political and geographic globes use the displayed game time, including
pending minutes, for sunlight and cloud drift. Pause holds the current light.
Statistical palettes keep their usual lighting. **Reduce motion** turns off
the cycle and shows confirmed tactical positions immediately. The same
positions appear immediately while paused.

The original Profile fields `edtName` and `frmAIAggressivenessMtr` now
edit the local display name and the world's aggression level. The name
stays in the client settings file and never identifies an actor. Apply
validates the local draft first. A changed meter then sends a separate
`ChangeAIAggressiveness` order. The server checks the session principal,
the country grant and a finite level in [0, 1]. A rejection leaves the
meter available for correction. Local settings remain committed. A missing
receipt after 120 seconds releases Apply without an automatic retry.

The server saves the level under the isolated profile's `sp2/ai_options.json`
before publishing it. New worlds prefer this override to the imported
client option. A damaged override falls back to the installed value.
Restoring a world uses its own level, with 0.5 for older saves lacking it.
No setting here can grant control over the player or activate foreign AI.

Autosave defaults to off. Its monotonic timer starts with the view and
includes time on pause. The minimum interval is one minute. Incremental
names append 0000 through 9999. A new base name resets the counter.
The server requires a valid session player, reserves quick for F3 and
requires an automatic marker on every existing generation, including any
recovery copy. A manual save converts the slot back to manual ownership.
The marker is display metadata only. Loading through the normal picker
starts a fresh timer, restores the clock on pause and keeps the profile counter.

Source references are `sp2_game_options_window.cpp` (initialization,
UpdateAutoSaveOptions and Save) and `sp2_data_control_layer.cpp` (2251ff).

## Single-player Free Play

A new game has no scripted victory condition or time limit. **Find country**
filters the active roster by name, code or exact ID. Filtering out a selection
disables **Start Free Play** until the player selects a visible country.
**AI for other countries** defaults to on before starting, with a manual off option.
The server validates the selected country and starts on pause. The player's
three adviser modes start on manual.

The hourglass opens the clock menu. On pause, use **Enable AI for other
countries** or **Stop AI for other countries**. The menu reflects the latest
confirmed management state and waits for the command result. The server
rejects changes made while running or without the player's grant. The
aggressiveness slider changes policy independently of the management toggle. Suspending
administrations retains their review history.

Core's optional `NewGameToggle` lets the module encode its own selection.
SP2 sends the country ID with `:ai` or `:manual` for a new game. Bare IDs
retain the launch default from `OPENPOWER_SP2_FOREIGN_MANAGEMENT` (unset or `1` enables AI; `0` selects manual play). See the
[scripted launch example](../../README.md#play-with-computer-controlled-countries).
The preview, direct launch and save browser still use the existing session
provider. A checkpoint restores its own country, grants and management state
on pause, ignoring new-game settings. Legacy SP2 checkpoints without a mode
default to Free Play. Other modes and invalid grant sets are rejected.

The original earth context submenu opens Thematic Maps. Each session owns
its local map selection. Rank colors use the SDK's ordinal rank divided
by the number of observed countries, interpolated from blue to red.
The existing engine legend uses GML rows with flag keys separate from
display codes. The selection changes the inspection target and camera only.
Diplomatic Relations uses the inspected country's observed pairs. The SDK
colors its own territories beige and interpolates from yellow toward green
or red for positive or negative relations. Population ranks territories
by the sum of three live cohorts and orders legend rows by country totals.
An incomplete country total is omitted. See SDK Server/Source and
Client/Source sp2_general_event_handler.cpp lines 112–144 and 375–398.
See [source bindings](../ui_port_inventory.md) for the SDK references.

Nuclear Strength follows Military Strength in the SDK Earth submenu
(`sp2_background_earth.cpp:4011`, legend 101117). It uses the existing
Thematic_Map_Legend with an estimated ranking. The six ranked countries
in the local day-zero world use normal overlay alpha 200. Other territory
IDs retain transparent overlays and remain pickable. Clicking a legend
entry changes inspection and camera without sending an order. The
Strategic_Warfare window sums the selected country's saved quantities.
See [strategic inventory](05_military_and_covert.md#strategic-inventory)
for the limitations of each value.

Right-click captures a map region and an independent marker. The popup
uses the engine HUD menu rows and nested menus. Inspect territory commits
the clicked highlight. Country information inspects the political owner.
Relations (101663) opens Relations_Window for the player and that foreign
owner. Quick Treaty (101664) opens the same Treaty_Details_Window as New
treaty. It returns inspection to the sponsor and requires explicit confirmation.
An open editor or pending command prevents replacement. Economic and weapon
embargoes place the target on B. Eight shared-side shortcuts invite the
target on A, including Alliance. Hide Alliance for current allies or
opponents. Its Relations setting stays locked to Not at war in the
existing editor (`sp2_background_earth.cpp` lines 8696–8706).
Military trespassing right (100596) invites the foreign
country on A with the player on B. The menu hides that choice for an
active access agreement or hostilities. Add_Remove_Window limits access
to one country per side. See `sp2_background_earth.cpp` lines 8731–8744.
Economic aid invites the clicked country to donate on A and
places the player on B, including after Add_Remove_Window edits. Starting
from New treaty instead places the player on A to offer aid. Changing the
type resets the draft and the player's side. See SDK 1.5.7
sp2_treaties_detailed_window.cpp lines 798–808 and the
[response and settlement rules](../history/treasury_and_diplomacy.md#voluntary-economic-aid).

Request war opens the same editor with the player attacking and the
selected political owner defending. The original confirmation slot reads
Declare War. Only that click issues a bilateral declaration. Cancel closes
the draft locally. The editor offers one opposing country and no
additional attackers. MIL → War List shows the two principal positions
after the server responds. See [war participation and peace](05_military_and_covert.md#war-participation-and-peace).

Request debt relief opens a private request with the player on B and
the foreign payer on A. Assume foreign debt reverses those roles, with
the player on A and the clicked debtor on B. The editor shows the
player's current debt or share in the
existing description field. [Settlement](../history/treasury_and_diplomacy.md#foreign-debt-assumption-evidence)
uses balances and weights at final consent. The shortcut requires observed
debt and positive payer strength. New treaty also supports multiple parties.

Request military withdrawal opens Treaty_Details_Window with the player
requesting on A and one visiting country on B. It appears when the visitor
has groups inside the player's military control or headed there. The draft
uses the existing description to show both counts. New treaty uses the
same command, with one visitor selected in Add_Remove_Window. Neither
opening nor cancelling the draft changes a route. See
[military withdrawal](04_politics_and_diplomacy.md#military-withdrawal).

Quick Treaty supports nineteen shortcuts across seventeen treaty types.
On a foreign territory, Liberate regions offers to return the regions
the player controls for that political owner. On the player's own occupied
territory the submenu contains only Request liberation. The request
addresses the clicked military controller. Both directions open the
existing Treaty_Details_Window and require confirmation. The eligible
list is limited to the parties with matching holdings. The description
shows the count and includes IDs when they fit. See
[region liberation](04_politics_and_diplomacy.md#region-liberation).
Annexation (18) opens the same editor for a foreign political owner when
the player controls eligible regions. Confirming sends the displayed
region set for server validation. See [regional annexation](04_politics_and_diplomacy.md#regional-annexation).

Thematic Maps (101135) checks the active mode.

Geographic (101108) shows the installed terrain without a ranked legend.
Keep every region ID in the picking raster and set the political overlay
alpha to zero. Political Control restores the owner colors. Both choices
are local to the client. See `sp2_background_earth.cpp` lines 8205–8218.

Empire (101110) follows Geographic in the original submenu. It compares
the inspected country with the political and military controller of each
region. Joint control is green, military control alone orange and political
control alone yellow. Pending claims in `sp2_annexations` replace orange
with TakenBy (26, 69, 88) and yellow with TakenFrom (68, 5, 5).
See SDK `sp2_data_access_layer.cpp` lines 1485 and 1493 and
`sp2_thematic_map_legend_window.h` lines 35–59.
Where neither controller is the inspected country, the political owner's
hostility, alliance or military access determines the color, in that order.
Access alone does not add a country to the allies list. Neutral and
unknown regions reveal terrain and retain their picking IDs.

The existing Thematic_Map_Legend lists the inspected country and the
distinct allies that received allied colors, in country ID order. The
legend's three labels are Ally, Selected and Enemy. Clicking a row changes
inspection and camera and refreshes colors even on pause. Sources in
SDK 1.5.7 are `sp2_data_access_layer.cpp` lines 1453–1519,
`sp2_general_event_handler.cpp` lines 303–320,
`sp2_thematic_map_legend_window.h` lines 35–59 and the corresponding
window implementation lines 137–162 and 325–331.

GDP Growth (101114) follows GDP (101113). Rank the signed
[annualized observation](03_economy_and_budget.md#scheduled-indicators)
from high to low using the same legend and color scale as GDP. Exclude
inactive countries, missing or nonfinite values and the exact SDK sentinel
−1. Negative growth below −1 is still meaningful. Hide this entry when
there are no rankable observations. See SDK Server/Source
`sp2_general_event_handler.cpp` lines 182–185 and 285–311.

The nested Resource Production menu (101136) uses the installed resource
labels 100359–100385 and the existing legend prefix 101477. Region colors
rank raw volume times the country's effective modifier under joint
control. Occupied regions enter the ranking at zero. The legend uses the
national snapshot, which may predate a regional change. Resource Balance
(101112) ranks countries by the sum of domestic supply minus demand over
all 27 resources. See SDK Server/Source/sp2_general_event_handler.cpp
lines 203–209 and 251–311.

Population Density (101123) uses the same server file, lines 145–170.
Color by population divided by land area. Rank countries by the arithmetic
mean of their regions' population divided by total area, including water.
Use REGION_ID to join the four land classes and AREA_WATER from the
isolated database extraction. See sp2_data_access_layer.cpp lines 539–549.
Omit zero denominators. Missing area or raw production columns keep
their corresponding map options hidden on older checkpoints.

Check projected marker centers after each zoom or camera change. Use
the same displayed marker for click, drag source and right-click targeting.
The [fleet check](../history/free_play_readiness.md#fleet-check) exercises the engine's
bounded overlap handling. A moved flag leaves the underlying region and
the group's saved coordinates intact. Zoom in on crowded stacks.

Right-click a selected player marker for [Change status](05_military_and_covert.md#group-readiness).
The group title takes precedence over the territory under its screen rectangle.
Keep Merge for other selected groups. Right-click terrain to choose a destination.
This menu uses the existing engine submenu controls. A pending order belongs
to the group in the server snapshot and survives closing the unit list.

**Deselect** (101101) clears all selected markers and closes an open unit
list locally. **Split** (102094) requires one eligible group. See SDK
`sp2_background_earth.cpp` lines 3827–3830, 8337–8346 and 8369–8381.
Use the existing `Split_Group_Window` with both `lstGroup` lists and
`lstUnitSplitItem` rows. Select a row and press the arrow toward the
destination to open `Unit_Split_Window`. Its meter starts halfway.
Group B receives the integer part of the indicated share, Group A the
remainder. Closing this child moves B to the right or A to the left.
Split equally rebuilds the draft from the source, leaving the smaller
half of each odd stack in the original group. Closing the parent discards
the draft. Apply requires two nonempty groups and waits for one receipt.
See `sp2_group_split_window.cpp` lines 93–187 and 340–467,
`sp2_unit_split_window.cpp` lines 54–135 and the
[server contract](05_military_and_covert.md#splitting-a-group).

**View units list** (101103) opens the existing `Unit_List_Window_New`
for the first group in ascending numeric ID order, including a multi-selection.
The click must identify a selected marker and every selected group must
belong to the local player. Inspecting a foreign country does not change
the principal. This shortcut restores the player's inspection target.
The military and budget buttons open the country roster. L toggles it.
A new marker selection refreshes an open roster. A closed list drops its
group filter, and a disappearing row clears its selection. Changing the
list preserves any outstanding command receipt.

Sources are SDK `sp2_background_earth.cpp` lines 4227–4238, 4531–4542
and 8355–8367, `sp2_military_window.cpp` line 152 and
`sp2_budget_window.cpp` line 326. For the list itself see
`sp2_unit_list_window_new.cpp` lines 31–32, 47–108, 140–156, 186–214,
449–504, 589–617, 1020–1050 and 1417–1484.

Bind `frmInner/frmList/cboUnitType` to the installed type labels and the
design's type ID. Sort initially by type name, then toggle direction on
each header click. The eight sort keys are type, quantity, training,
design name, status, annual upkeep, price per unit and sale flag.
Position is display-only. The row template is `frmUnitListItem`.
The source has a 753-pixel row frame at x=10 and a separate 14-pixel
`scrList` at x=762. The native child includes the scrollbar in its own
width. Use the combined 766-pixel span to keep `picSell` visible without
moving any row slots. Start at 12 logical pixels and measure the text
at 11, 10, 9 and 8 in order only while it exceeds the column width.
Keep full precision for sorting and the full
name, status and large amounts in the row tooltip.
The clickable identity always follows the unit ID through sorting and
filtering. Double-click equipment to inspect its design. Type 1 has no
design shortcut. The rank column uses 0–3 with the rank name in the
tooltip, + during training, and a separate $ for a sale listing.
The row quote uses the military model for one record and multiplies it by
0.1 for listed units or 2.5 for training units, with sale taking priority.
These are presentation estimates. Only server settlement changes cash.
Missing inputs yield N/A.

Two plain clicks on the same deployed marker within the engine's
350 ms and nine-pixel limits open the same group roster. A drag, Ctrl
or Shift selection, stale marker, different player or foreign group
cannot trigger the shortcut. See SDK `sp2_background_earth.cpp`
lines 4201–4224.

Ctrl-click adds or removes a row. A plain click replaces the selection.
Sort changes preserve the ordered IDs. Filtering a unit out removes it
from the targets, including after returning to All. The buttons show
the number of affected records for a multi-selection. Train requires
all selected units to be eligible. Sale applies to eligible equipment,
including removing existing listings. Legacy listings can be removed
even for personnel. Mixing listed and unlisted records toggles each.
The client omits infantry from new listings even in mixed selections.
This is stricter than SDK `sp2_unit_list_window_new.cpp` lines 216–224
and 331–386, which enable Sell for eligible equipment, then iterate the
whole selection. The UI does not change the server's market rules.

Training in both rosters opens the installed `Generic_Question_Window`.
Show the total charge and the longest course in `lblMessage`. Only
`btnOk` sends the selected records in a single military command.
`btnCancel`, closing the underlying list or a change to the quoted
selection discards the question. See `sp2_data_control_layer.cpp`
lines 2108–2178 and `sp2_generic_question_window.cpp` lines 15–38.

The reserve window uses `lstUnitDeployItem` under each existing
`lstDeploy`. Show quantity and design in `txtName`, the grade in
`picTraining` and the current course in `frmProgress`. Numeric grades
and branch abbreviations stand in for the source pictures. Use the
published clock and the course start and completion days. A unit remains
unavailable until the server removes its queue entry. Clear selection on
a tab change. Exclude existing courses from both actions and elite units
and strategic stacks from training. Capital deployment accepts supported
land, air and strategic reserves. The strategic tab follows the nuclear
world option. Show the increase in Strategic_Warfare only after the
authoritative inventory update. See
[strategic deployment](05_military_and_covert.md#strategic-reserve-deployment)
and `sp2_unit_ground_deployment_window.cpp` lines 122–123, 204–249,
300–391, 510–538 and 610–622.

Drag an existing reserve row onto exposed terrain or water. Dragging
a selected row uses the current selection, excluding units in training.
Dragging an unselected row orders only that stack. The module sends a
separate `deploy_at` request for each eligible stack. The server validates
each order and the arrival independently. See the [destination rules](05_military_and_covert.md#player-reserve-deployment-on-the-map)
and `sp2_unit_ground_deployment_window.cpp` lines 449–462 and 510–546.

### Player unit designs

From `Unit_Design_New`, open `Unit_New_Design` with `btnNewDesign`.
Keep the original specification column and the two actions. The compact
314 × 481 layout omits the cosmetic model and parts column. The action
buttons move left by 352 logical pixels. The engine already supports
a window size override. The module uses that public option without
modifying the loaded GML or scaling the characteristic controls.

Use the installed type names, the 30-character name field and twelve
technology meters. Changing type resets the levels. Each meter shows
the selected level and the current research ceiling. The quote uses
the same calculation as imported designs. Opening, editing or cancelling
sends no command. Confirm once and wait for both the successful receipt
and a newer matching catalogue entry. On refusal keep the draft editable.
The factory selects the committed model and its domestic producer once.
A separate Build action places the order. See [player design rules](05_military_and_covert.md#player-design-rules).

### Order quantities

The two GML numeric fields are `frmDesignList/frmCost/frmQty/edtText`
in `Unit_Production_Window` and
`frmBorder/frmInner/frmDesignList/frmUpdatableValue1/edtText` in
`Unit_Buy_Used_Window`. Both accept decimal digits through the anchored
text editor to preserve whole quantities above the REAL32 integer range.
Keep the two step buttons. An incomplete, fractional, zero or oversized
entry has no quote and cannot send a purchase or production command.
Revalidate against each snapshot. Never silently reduce a requested
quantity to match a smaller listing. The existing one-unit initial
selection is local. SDK 1.5.7 initializes production to 50 and a newly
selected used listing to the full lot.

For infantry, show the authoritative [recruitment allowance](02_demographics_and_infra.md#recruitment-allowance)
in `txtUnitCost` with `lblTotalUnits` and label `btnBuild` Enroll.
The server already debits all requested recruits on acceptance. Subtracting
unshipped orders again on the client would double-count them. Keep the
total price visible. For equipment use the unit price and a maximum of
1,000,000. For used units use the current lot size. See SDK
`sp2_unit_production_window.cpp` lines 80–87, 136–138 and 587–612 and
`sp2_used_unit_window.cpp` lines 61–62 and 375–384.

### Used equipment

The used-equipment window reads `sp2_selling_units` from the server.
In `Unit_Buy_Used_Window` filter `cboUnitType` by the types in the visible
offers, retain the chosen type while available, and show quantity and
design in `lstUnits`. Keep the seller in `frmDesignList/edtUnitName`
below the list. The design name in the preview area belongs to a different
control. Use `edtUnitName1` and `edtUnitName2` for the unit and total
prices. See SDK `sp2_used_unit_window.cpp` lines 58–71 and 172–289.
Selection must not submit a command. The purchase needs a server receipt
and an updated quantity or removed listing. Model preview is unavailable.

Sale, disband and capital deployment issue independent commands in
selection order. Hold the controls until all related receipts settle.
Report completed counts and individual rejections in the existing
feedback slot. An earlier accepted command stands if a later one fails.
The SDK sends lists for disband and deployment. See the selection and
dispatch handlers in `sp2_unit_list_window_new.cpp` lines 216–386.

Right-drag to rotate the globe. Zoom with the wheel or hold Alt and
left-drag around the area to frame. The camera fits the selected area
using the current projection and viewport. A center outside the globe
leaves the camera unchanged.

The selected group's existing I/G/N/A plate shows living infantry,
ground, naval and air quantities. The module maps design IDs to the
installed type categories. Category 2 is air and category 3 is naval,
so their on-screen order differs from the table order. If a living
design is unresolved, ambiguous or outside those four categories,
retain the total and omit the breakdown. Fleet visibility still
requires the existing naval roster checks.

The nearby count and combined strength describe a screen stack.
They can span countries. At low zoom the renderer omits a counter
when it cannot fit next to the stack without covering another flag,
counter or the selection plate. Flag positions and hit tests are unchanged.

Left-click a deployed player group or drag a box around player flags.
The center of a visible flag must lie strictly inside the rectangle.
Shift adds and Ctrl toggles against the set at the start of the drag.
Right-click another region and select Move (101126), or drag a selected
flag to the destination. Right-click during a drag to cancel. A drop
issues the default regional movement even over another flag. Use the
menu for an explicit Merge or Attack. Neutral entry still requires
Unit_Attack_Confirm_Window. A drop cannot bypass player or group checks.
The original earth context menu handles the entire selection. The module
requests a separate server receipt for each eligible group in ascending ID
order. Each group remains at its departure point until simulation advances.
For a deployed non-naval group the server selects an accessible directed
path from the local graph. A parked group must first become ready. This
takes four days or two under military dictatorship. Rerouting preserves
the remaining delay. Each receipt identifies its group and destination.
Each region entry rechecks military access and updates the map coordinates.
The city closest to the original departure point remains the destination.
A cityless region uses its first vertex (SDK Server/Source/sp2_unit_mover.cpp
lines 2259 and 2520–2576). Missing or ambiguous arrival data cancels the
remaining route. One day per region entered approximates travel time.
See [movement rules](05_military_and_covert.md#overland-movement).

Select a fleet and right-click water for Move or drag the marker onto
water. The menu retains the point at which it opened. A drop uses the
release position. Mixed selections send orders only to groups eligible
for that surface. See [fleet movement](05_military_and_covert.md#fleet-movement).

Right-click another stationary player group for [Merge](05_military_and_covert.md#merge-at-a-meeting-point)
(101128). The server uses the marker's position even when its screen
rectangle covers water or another territory. Each source receives its own
receipt. A completed transfer drops the retired marker from the selection.

For a foreign country, inspect its territory and choose Country information.
The globe refreshes its visible groups even on pause. Select a player group,
then right-click an opposing land group for Attack (101127). Explicit Attack
can start a war immediately. Move into a neutral region instead uses
Unit_Attack_Confirm_Window with btnYes and btnNo before dispatch. The
country in the dialog is the military controller. See [land attack](05_military_and_covert.md#land-attack-and-declaration).

Rejected globe movement, merge and attack orders use Unit_Movement_Denial.
Only a terminal rejection for a military ticket sent by this view and
its current player appears in lstDenialList. Successful groups proceed.
The SDK anchors this window ten pixels from the top right
(`sp2_unit_movement_denial_window.cpp`, lines 50–80). The client groups
replies in one scrollable list with the latest snapshot first. This
grouping is a local choice. btnClose dismisses the visible replies and
leaves outstanding orders intact. Loading a checkpoint retains the journal
without reopening old denials.

Once contact occurs, left-click the battle label or its marker. A unit flag
takes precedence. Shift and Ctrl retain their group selection behavior.
The local player sees Battle_Window for a battle they participate in.
Other players see Battle_Info_Window with defenders on side A and attackers
on side B. The I/G/A/N counts are live quantities. Missing roster links
produce dashes. Closing the observer view sends no order and the view
closes automatically when the battle ends.

The globe uses the [first contact](05_military_and_covert.md#contact-and-military-control)
point stored by the server. Reinforcements and departures leave it in
place. Each side must still have a deployed group with a valid position.
For older encounters without a valid point, estimate the midpoint from
one such group per side, ordered by country and group ID, across the
shorter longitude arc. This display estimate never changes the saved game.

Participants can also open MIL and choose More under Conventional Forces.
If several encounters are active, select the contested region on the globe
first. Battle_Window reads the player's formations even while inspecting a
foreign country. Click a friendly posture arrow for a manual order, choose
a preset in cboStrategies, or use btnRetreat. Changing strategy before exit
can cancel a withdrawal. See [battle orders](05_military_and_covert.md#battle-orders).
The battle overview retains the installed 1024 × 768 frame at full size.
Below 1024 logical pixels the existing GML width fit compresses horizontal
anchors. Below 768 logical pixels the scene shortens and the original map,
separators, strategy picker and retreat button move together. Formation
positions use the space left after reserving their label and order button.
Unit positions use installed metadata. The display is static apart
from live formation and position updates. When a participant's battle ends,
Battle_Summary_Window shows the participants, reported losses and outcome.
Close it to return to the globe. A country leaving a continuing coalition
engagement loses control of the battle without a premature victory report.
There is no confirmed binding for cancel_move on the deployment button.

Event_Log includes military loss and recovery of home territory in the
existing regional feed. The server retains the latest 100 such changes
with a sequence, settlement minute, region, previous and new military
controllers and political owner. A transfer between occupiers has no
home-control notice. See SDK 1.5.7 Server/Source/sp2_data_control_layer.cpp
lines 4352–4385. The flag reflects the resulting controller, which may
differ from the winner shown in Battle_Summary_Window. Select a military
row and use btnGoto to center the camera on its region. This preserves
the territory selection and player and sends no order. See SDK
`sp2_event_log_window.cpp` lines 118–160. The regional
feed merges military and economic reports by time. Other receipts and
private messages remain separate.

Mail_Window uses a scrolling frmInner/lstMail of lstMailItem rows with
txtMail, btnView and btnDelete. The only footer action is btnDeleteAll.
The template has only frmInner. Render without a title bar so the first
row and both buttons remain visible at the source list offset (6, 7).
Foreign war positions include a game date, country and war ID. The
player changes their own position exclusively in War_List_Window.

### Bilateral cash offers

Bind both Trade_Detailed_Window cash entries to the existing Tab3
frmMoney/edtText. Preserve whole dollars through the text edit, package
and command. A single arrow press changes the entry by $1,000,000 with
a floor of zero. Reject malformed input and packages above 2^53 − 1.
The server rechecks the amounts and settlement authority. See SDK
GTradeDetailedWindow::InitTradeMoneyEdit and GUpdatableValue::OnMouseDown.

Use lstTradeSmallItem in both frmItems/lstItems lists during drafting
and review. Compact long figures in txtPrice, keep exact values on hover
and show both totals inset within frmBalance. Opening a ledger row shows
its current status. A receipt from a prior command must not mask it.

Send pending, unexpired incoming proposals to the recipient's Mail_Window.
Use the player principal even during foreign inspection. Keep private
offers out of Event_Log. View returns to the player and opens the matching
Trade_Detailed_Window after the target change. Show the national flags
and exact stored sums in the two frmMoney/edtText positions. Only the
explicit response buttons send an offer ID. Delete dismisses locally.

See SDK Client/Source/sp2_economic_event_handler.cpp lines 145–152,
sp2_data_control_layer.cpp lines 1355–1359 and sp2_trade_detailed_window.cpp
lines 189–192, 745–759 and 1346–1355. The [incoming cash test](../history/free_play_readiness.md#incoming-cash-proposals)
checks both answers and persistence.

### Technology trade

Use Trade_Detailed_Window on both sides of the proposal. Tab2 contains
cboType, cboTechnology, cboLevel, txtPrice and btnAdd. Use the four
research branches and twelve characteristics from the SDK trade
selector. Funding availability does not filter this list. Offer only
whole levels above the recipient's current maximum and within the
supplier's maximum. When none qualify, show No upgrade and disable Add.

Adding another level of the same characteristic replaces the previous
draft entry. Show the estimated reference cost in the selector and the
item list, separate from cash. Refresh both directions on a new research
snapshot or partner change. Block sending or accepting stale terms while
preserving removal, rejection and withdrawal. See the
[settlement rules](04_politics_and_diplomacy.md#technology-trade) and
[native verification](../history/free_play_readiness.md#technology-trade-and-continuation).

### Regional trade

Trade_Detailed_Window uses the existing Regions category, Tab1/cboRegion,
txtPrice and btnAdd on both sides. The list follows political ownership.
Keep region IDs separate from their localized labels. Refresh the price
and holdings on a new territory snapshot. Show N/A for incomplete
production data. A stale item remains removable and blocks submission.

Use lstTradeSmallItem for both cash and territories in a mixed package.
Show both flags, names, exact cash amounts and itemized assets when
reviewing a proposal. Regional value contributes to the comparison
meter. Only cash enters the two monetary fields of TradeAction. See
the [ownership and settlement contract](04_politics_and_diplomacy.md#regional-trade)
and [native exchange check](../history/free_play_readiness.md#regional-trade-and-continuation).

### Treaty eligibility and pressure

In Treaty_Details_Window use frmEligibleCountries/lstEligibleCountries
with five entries per lstTreatyEligibleCountryItem. Sort by code, then
country ID. Leave unused cells empty. Clear the proposal list for an
unset or punctual type. The visible list cannot authorize a command.

Use frmPressure/lstPressure with lstTreatyPressureItem for pending
sponsors. Show each sponsor's share of worldwide unit value and the
total for distinct sponsors. Format the total before rounding individual
shares. Show N/A when design prices are incomplete. Clear the list and
disable sponsorship on active agreements. Keep sponsorship separate
from the participants on either side. See SDK GTreatyDetailsWindow
Update, FillPressure, SortPressure and ApplyCountryConditions.

### Treaty participants and descriptions

Use the same Treaty_Details_Window for a proposal, inspection and reply.
Use the 283-pixel A list with lstCountryFlagCodeStatusDoubleItem for
one-sided treaties. For two sides use lstCountryFlagCodeStatusItem in
the 141-pixel A list and the original 140-pixel B list. Preserve a
populated B side on imported treaties. Order members by country ID.
Use the country code and flag with the full name on hover over the code.
Show ineligible proposal codes in red. On inspection, distinguish
pending, active, suspended and refused originals.

Read the 17 description IDs from the installed English GST during world
creation. Expand escaped line breaks. Show the current result, warnings or
financial exposure before the description in frmDescription/txtDetail.
The player can scroll to the end. Switching type returns to the beginning.
Older checkpoints without the strings retain the live summary. The
descriptions document the source game's intent. Check actual effects
against the corresponding server system separately.

See SDK Client/Source/sp2_treaties_detailed_window.cpp lines 359–386,
1308–1360, 1502–1698, 2022–2098 and 2351–2388 and the string IDs in
includes/common_lib/sp2_constants_str_id.h. On short screens shorten the
active and pending lists in Treaties_Window to keep New and View visible.

Viewing an invitation opens Treaty_Details_Window for the player. Only
that window submits a response after checking the current invitation.
Trade proposals open their own details as described above. Other notices
use Generic_Message_Window and btnOk. Its g_def_frame
boundary must remain visible above the titleless mail list. The engine
scopes the existing popup background and border to the message, including
early close and draw failure. Viewing or deleting a letter dismisses the
local copy. Neither operation changes the treaty. A [declaration notice](../history/free_play_readiness.md#foreign-declaration-check)
does not submit the player's peace position.
See SDK 1.5.7 Client/Source/sp2_mail_window.cpp lines 86–116,
sp2_treaty_event_handler.cpp lines 32–43 and sp2_data_control_layer.cpp
lines 1286–1295 and 1420–1437.

### Mission mail

Mail_Window lists the player's completed preparations by cell and
preparation minute. View selects the player's country and the exact
cell in Covert_Actions_Window. The player still decides whether to
execute or cancel. A subsequent preparation has a new identity. An
incomplete imported mission cannot create an actionable letter.

Incoming results and attempts to blame the player open the installed
Covert_Actions_Mission_Outcome_Attacked window. Its own btnExit closes
the report. A target sees the source flag on failure and Unknown on
success. A blamed player sees the target flag and the shorter layout
without the outcome row. The local mailbox remains the entry point
even when Covert Actions is open. Opening, dismissing or deleting a
letter never requests a simulation action.

See SDK 1.5.7 Client/Source/sp2_data_access_layer.cpp lines 1150–1178,
sp2_data_control_layer.cpp lines 1380–1419, sp2_military_event_handler.cpp
lines 77–178 and sp2_covert_actions_mission_outcome_attacked.cpp lines
91–205. See also [mission news](05_military_and_covert.md#mission-news)
and the [native replay](../history/free_play_readiness.md#mission-mail-and-news).

### Public event log

The titleless Event_Log uses its existing four filters, lstEventLogItem
and btnGoto. Country A supplies the flag and code. War and ceasefire
reports name country B. A recorded election names the winning party
with the stored name key or its observed party ID when unavailable.
Constitutional_Form can submit martial law and a capital move in one
order. Show each real change in the political filter. The declaration
points to the previous capital, the move to the new one, and a later
repeal to the seat at repeal time. The server records these points
before subsequent relocation. A loss of the final capital has no map
destination. A simultaneous region exchange reports only each country's
net capital relocation. Failed and rolled-back changes emit no public report.
Keep successful constitutional receipts in Mail_Window, including both
orders after a quick save. Unrelated receipts and rejections retain
their existing feed behavior.
See SDK `sp2_politic_event_handler.cpp` lines 62–67 and
`sp2_data_control_layer.cpp` lines 482–527 and 4313–4348.
The event feed shows a public report once even if Mail also has a
personal reply. The player's command receipts and private notices
retain their own visibility rules.

For regional trade and completed annexation, SDK 1.5.7
`sp2_data_control_layer.cpp` lines 4411–4440 record the new political
owner, former owner and region. Each committed transfer adds one public
report, including a transfer under continuing third-party occupation.
The political filter is a presentation choice because the SDK reads the
category at runtime. The flag identifies the new owner. Go to event
targets the region even if its owner has changed again. The public record
contains no proposal terms. Mail retains the participant's claim status.
The feed suppresses a duplicate completed claim when its report is present.
Manual acceptance uses the displayed minute for the whole exchange,
including military control and capital moves. Managed acceptance and
scheduled annexation use the simulation minute.

The client places dated world reports in reverse time order. It retains
up to 50 visible entries per category, including local notices after
the dated reports. The underlying regional history retains its existing
100 entries. See SDK 1.5.7 Client/Include/sp2_event_log_window.h line 16,
Client/Source/sp2_event_log_window.cpp lines 118–160, 268–321 and 342–404.

For country news the server records the capital coordinates when the
event happens. This preserves the SDK's InsertPendingNews behavior
(Client/Source/sp2_data_access_layer.cpp lines 758–782) after relocation
or checkpoint restore. Missing or ambiguous locations disable btnGoto.
Regional reports retain their region target. Hiding the active row clears
its selection. Camera navigation sends no order and cannot change the
player or selected territory. See [native checks](../history/free_play_readiness.md#public-news-check).

### Player history and clock

History_Window uses the player country even during foreign inspection.
The server records one initial observation and one per committed day,
retains up to 730 and saves the series with the world. The SDK graph
defaults to Population, summed from the three territory cohorts. Budget
uses annual ledger balance. Missing samples stay absent. Fiscal settlement
diagnostics are separate from the chart.

Open the hourglass (`hud.clock`) for Resume or Pause (`clock.toggle`)
and five speed choices (`clock.speed.1` through `clock.speed.5`). A speed
change preserves pause. The server checks the session principal and country
grant. Foreign inspection does not change clock authority. Client controls
wait for a matching receipt and display the authoritative snapshot.

The server's 100 ms step credits 3, 6, 12, 60 or 240 game minutes according
to the OpenPower speed contract. These are targets, not measured throughput
or a claim about the original title. Only completed 1,440-minute intervals
commit the SP2 scheduler and domain systems. The HUD includes accepted
pending minutes. A save retains the pending day, fractional minute credit,
selected speed and system checkpoints. Loading never charges offline time.

Run ./quality.ps1 verify for synthetic transport coverage. To exercise the
native UI from the engine root with a fresh source world, set PYTHONPATH to
the engine root and run python ../OpenPower-SP2/tests/native_client_smoke.py.
The probe uses a temporary profile and records no game assets.

Each input command ID must be unique for the entire probe, including
after returning to setup. Reuse the widget target for a repeated click
and give that click its own ID. The bridge keeps its receipt history
when a new game replaces the previous one.

## Phase 4.1 strategic interface

### Game typeface

Use GNU Unifont for broad language coverage and predictable character
widths. Install [GNU Unifont 15.0.01 TrueType](https://ftp.gnu.org/gnu/unifont/unifont-15.0.01/unifont-15.0.01.ttf)
locally as `modules/sp2/assets/fonts/main_font.ttf` (ignored by Git).
The tested file has SHA-256
`299459bc34e915b1c18dd38677739f41d0b2a6d79b93f480cd157ef24da675ab`.
Check the startup log for the primary font and merged icons. The bundled
DroidSans fallback permits startup without the asset. Its captures cannot
verify Unifont layout. Retain the engine's 14 logical pixels. Allow two
cells for wide glyphs. Record a deferral only if a severe layout failure
cannot be corrected promptly.

### Native input isolation

The unattended smoke sets `OPENPOWER_TEST_ISOLATE_INPUT=1` with bridge
artifacts enabled. ImGui accepts queued input during synchronous bridge
dispatch and explicit probe events. Between these calls, desktop pointer
motion and modifier events must not change the automated ImGui gesture.
Leave the flag unset for manual inspection. This controls the ImGui event
queue only. Continue checking underlying map selection, visible destination,
server receipts and resulting snapshots independently. Do not retry clicks.

### Country inspection and borders

Follow a territory's unique political owner without transferring the local
principal. Show military control separately. Clear private drafts and
refresh the displayed country when switching targets. Present birth and
death rates as percentages in Country_Information_Window. Use the existing
Internal_Laws organization list for status, share and name. The imported
in-power flag takes precedence over the party's stored legal status in
that list. This display rule grants no authority to change an incumbent.
Match the leader to a unique party
of the current regime. Show recorded pressure and saved election information
without inferring a historical series. The data inspector searches complete
rows before column paging and must invalidate results on table replacement.

Keep recorded migration rates visible. Closed borders contribute zero to
the effective balance. The two Internal_Laws combos draft Closed or Open
alongside other policies. A single InternalLawsAction applies the batch.
Missing flags cannot be inferred. A legacy world with incomplete law data
can submit one available DomesticAction if its border and relation data
are complete. [Border policy](04_politics_and_diplomacy.md#border-policy)
applies diplomatic reactions and the emigration stability change only
after acceptance. The probe verifies that drafts have no effects, restores
each flag and compares all countries, all bilateral relations and the
public event sequence after each receipt. Reopening a border is a separate
decision with its own consequences.

With the standard native smoke command, set OPENPOWER_NATIVE_BORDERS_ONLY=1
or OPENPOWER_NATIVE_TREATY_ONLY=1 for the two focused workflows. Clear both
for the full run. In Treaty_Details_Window choose Economic partnership,
enter a name, use Modify to add Albania to A, apply the participant list
and confirm. The player's private proposal must be pending with no B
members. Inspect the executed receipt and the published treaty separately.

### Policy close and table input

POL subwindows use the same close request for navigation and the title
button. Keep the parent content visible beneath the confirmation and
the pending draft immutable until the matching command result.
An executed result clears it, rejection cancels the close and permits
correction, and Discard returns without dispatch. Clear private edits on
loss of ownership. A missing country cannot supply permissions. Never
split a compound law edit into independent writes on a partial checkpoint.

The government selector and Override remain disabled. SDK 1.5.7
`sp2_constitutional_form_window.cpp:174–179` selects military dictatorship
for Override. It is a regime change, not a change to a saved date.
The reference client also considers 75% control and non-hostility for
foreign regime change. This does not grant SP2 inspection authority.
The server must validate the session principal independently.

SDK table row IDs cover the full selectable width. Column resizing starts
in the header so the body remains selectable at separator positions.
Use the live logical rectangle for bridge input. A new setup view must
publish a stable control and reflect the chosen country or checkpoint
before the next launch action.

Press F3 to save the authoritative world to quick. Clicking Save on the
system bar opens Save_Game_Window. Choose a name of 1–64 letters or
numbers, internal spaces, underscores or hyphens. Windows device names
are reserved. Confirm replacement of an existing slot or cancel to keep it.
Both paths wait for a server receipt. F10 returns to setup.
Load from setup or press F4 in game to toggle Load_Saved_Game. F4 is
disabled while a save is pending. Selecting a slot has no effect
until submission. The engine rechecks the active profile, completes the
UI frame and replaces the session. B toggles Budget. The central dock
starts with the country flag.
The three meters follow their respective ToggleBar icons, including when the
viewport requires the compact launcher. The four ToggleBar icons launch POL, MIL,
ECO and DEM. Economy opens Budget through economy.budget_btn. F1 opens help,
F5 objectives, F6 history and F9 diagnostics. Right-click the map to inspect
selection or access settings. Advisor delegation stays disabled.

The bottom strip shows the authoritative date and pause flag, selected
territory and owner, player country, funds and annual receipts. Names and
codes are sourced locally on import and persisted per world. Legacy
checkpoints can show numeric labels. Flags use profile-local BYOD textures. Selecting another country changes the
inspection target only. It cannot switch the command principal. F3 captures committed values only.
Apply pending drafts first. Budget's save control requires a clean draft.
A matching receipt controls feedback. Launchers and drafts belong to one session.

### Stock country and military facts

Use a new world to import the additional fields. Older checkpoints retain
their original tables. The client never fills missing prices with simulator
defaults or queries an installation while drawing.

- GSS country records provide demographic counts, illegal and official sets,
  political pressure, missile defense, nuclear readiness, infrastructure,
  telecom, area and land cover. Climate uses the saved string ID. For group
  names, join LANGUAGE and RELIGION IDs to local GST entries. Percentages
  use each saved group total. A missing or zero total has no share.
- SDK 1.5.7 references include GCountryDataHolder serialization,
  EInternalLaws, GInternalLawsWindow, GCountryInformationWindow,
  GUnitProductionWindow and GDCLInterface::CalculateUnitCost.
  The [manual](https://pdfcoffee.com/sp2-manual-pdf-free.html) describes
  demographics under Internal Laws and used and foreign orders on page 33.
- The saved design type is byte 28. The twelve byte offsets in
  sp2_importer/design_prices.py follow SDK argument order. Price in REAL32
  before applying any order modifier. Infantry uses InfantryValue from
  config/common.xml. Require complete production rows and military/unit_types.xml
  definitions. New worlds also require military/types_characteristics.xml
  and military/efficiency.dat, either loose or inside sp2.glm for the latter.
  No SDK library, emulator or Internet access is required to play.
- Shared designer 0 and the player's own designs are eligible for domestic
  production. Owning foreign equipment grants no production rights. Nuclear
  orders require completed research. The server validates the request and
  remains the exclusive writer of balances and queue state.
- New worlds carry the decoded `mili_manpower_available`. Enrolling infantry
  consumes that allowance and the same number of working-age residents.
  Cancellation returns only the unshipped quantity. Disbanding returns
  existing personnel. SDK sp2_data_control_layer.cpp lines 5076–5094 and
  5181–5268 weight the regional changes by population. Use whole-person
  remainders ordered by territory ID to conserve small orders, capped by
  the available working-age cohort. This rounding rule is an approximation.
  A checkpoint without the allowance cannot authorize new recruitment.
- Use EMilitaryStatus in sp2_constants.h lines 534–550. Ready is 1,
  Fortified 2, Moving 3, InDeployement 4, Attacking 5 and ReadyToDeploy 10.
  The last is the permanent reserve, constructed by sp2_unit_mover.cpp
  lines 680–699. Units for sale, in training, delivered by production or
  purchased enter their owner's reserve. A full purchase retains the
  unit ID. A split retains the seller's ID and assigns the buyer a new one.
  See sp2_data_control_layer.cpp lines 2101–2244 and 2635–2653 and
  sp2_unit_mover.cpp lines 2675–2720. Deploy through Unit_Ground_Deployment_Window.

Run tests/audit_ui_layouts.py locally with SP2 and engine roots on PYTHONPATH to
compare all compiled template hierarchies, types and local rectangles against the installation.
The [port inventory](../ui_port_inventory.md) lists remaining dependencies.
For the native probe use only the engine on PYTHONPATH. OPENPOWER_NATIVE_SIZE
requests a window size. OPENPOWER_TEST_PIXEL_RATIO optionally emulates
monitor metrics during map interaction and navigation. Capture local frames
with OPENPOWER_NATIVE_SCREENSHOT and OPENPOWER_BUDGET_SCREENSHOT. Set OPENPOWER_PANEL_SCREENSHOTS to an external folder to capture each registry window. Keep
BYOD screenshots and inputs out of Git.

Set `OPENPOWER_NATIVE_FEEDBACK_ONLY=1` for the [Free Play interface probe](../capability_verification_matrix.md#block-11-verification).
It submits two advisor changes, then checks that catalog inspection, camera movement and command history leave the command count unchanged.
Run `OPENPOWER_NATIVE_MOVEMENT_ONLY=1` separately to exercise day progression, the GDP growth overlay, F3, setup restore and in-game F4 restore.
Clear both flags for the full workflow.

### Window and control review

Set OPENPOWER_CONTROL_REPORT to a local JSON path when running the native
probe. Use python tests/audit_panel_controls.py PATH from the module root
to compare the report with the authored Python entry points and compiled
GML. This reports static identifier candidates, direct registry destinations,
and initial semantic widget observations. Raw draw calls and generated paths
are excluded from the summary. A reference literal absent from that frame
may be a dialog, dynamic ID, filtered row or conditional control. Review each
against its presenter and an appropriate snapshot before classifying it.
A GML child named btnFill may be a meter segment. It does not imply an action.

The native sweep additionally records PARTICIPANTS, COUNTRY_MORE_INFO, GUIDE, ANALYTICS,
EVENT_RULES, ECONOMIC_HEALTH, RECEIPT and TARGET under OPENPOWER_PANEL_SCREENSHOTS.
Keep captures and reports under a local temporary path. The app reads party
names from the local English string table during import and persists the
display mapping per world. The current government determines the party list.
An invitation deep link clears stale treaty filters in the same UI session.
Training and listing use selected domestic units. Commercial requests
require complete simulation inputs and player authority, including on the
server. Display-only class IDs cannot satisfy that check.

### Player orders on the paused world

The public UI submits intents through the existing command transport. Resolve
the session principal before matching action types in sp2.interactive. All
nested edits succeed or roll back together. A matching command ID and a new
snapshot establish success. A click or a local preview alone cannot do this.
See Repowise abe39915. Keep all BYOD sources and generated captures local.

| Workflow | Authoritative inputs and checks | SDK 1.5.7 reference |
| --- | --- | --- |
| Constitution | The stock GSS zero date 643137408000 decodes to 2001-01-01. Decode elections with zero-based months and days and fixed 31-day slots. Hide under martial law. Apply the 0.04 stability delta once per transition before a simultaneous capital move. Require both forms of control and apply a 5 percent proportional loss on relocation. | Hector/golem_date_time.h, sp2_constitutional_form_window.cpp, sp2_politic_event_handler.cpp, ChangeMartialLaw and ConfirmChangeCapitalID |
| Internal laws | Combine nine saved flags, eligible party bans and group status changes in InternalLawsAction. Keep at least one permitted language and religion. Use actual population shares. | EInternalLaws and sp2_data_control_layer.cpp, manual pp. 17–18 |
| Economic health | One DomesticAction or an atomic BudgetAction for the pair. The source rate buttons step by 0.1 percentage point. Reject malformed or out-of-range fractions. | ChangeInterestRate, sp2_economic_health_window.cpp and sp2_constants.h |
| Resources and trade | Validate the resulting sector management mode including old one-field writes. Reject simultaneous manual imports and exports. Only the other party can accept a live cash proposal. Recheck funds at settlement. | sp2_resources_window.cpp and sp2_economic_event_handler.cpp |
| Military and covert | Verify ownership and status before disband, capital deployment, research starts, cell creation, training and retirement. Clean dependent references and preserve unrelated countries. | Unit and covert event handlers and local manual pp. 32–33 |
| Research | Read four double branch shares, five by twelve double/float pairs and trailing clock from the 760-byte research block. Ignore unused infantry cells. Preserve the saved allocation total and reject any proposed level changes. | GResearchInformation::OnSave in sp2_country_data_holder.cpp and sp2_unit_research_window.cpp |
| Diplomacy | Preserve separate pending participants on both sides and sponsorship. Never let a proposer provide another principal's acceptance. | Treaty participant dialogs and diplomatic event handlers |

A new world imports the saved capital, live city population joined to local
CITIES, region labels and research matrix. Restore keeps the checkpoint's
own schema. A missing research vector, capital or city table cannot grant
write access. For the remaining differences see the [inventory](../ui_port_inventory.md).

## Phase 2: native session lifecycle

The engine contributes the lifecycle screens; SP2 contributes only its data
bindings. `MainWindow.configure_menu(discover_setup)` installs the module
`SessionSetup`. After a non-direct boot READY, the window shows
`ModuleSetupView`: a country list bound to `SessionSetup.choices` over a cached
read-only preview snapshot, a checkpoint browser over
`profile_save_directory(config, "sp2")`, and the Start/Load actions. Selections
travel as session overrides (`save_name`, `player_tag`); the server revalidates
the country and principal before the session becomes authoritative, so the
preview can never grant authority.

`ModuleView` exposes `menu.return`. Returning shuts the authoritative session
down first and reopens the setup screen with the cached preview: no authoritative
world runs on the menu. Starting a session replaces the previous one through
`window.setup()`, whose boot thread shuts the previous proxy down before the new
factory call. The setup screen is skipped once overrides exist, and for
`direct_launch` modules.

Native evidence (engine root, temporary profile, real Arcade/ImGui/IPC and the
production SP2 world): setup country select, new game, authorized DomesticAction
applied (`status: executed`), checkpoint save, menu return with `session is
None`, checkpoint restore with the persisted tax verified equal, and
`FORBIDDEN []` for Base/legacy layout imports. Regression coverage:
`tests/test_session_lifecycle.py` (profile-scoped discovery, invalid country
startup failure, repeated replacement without leaked processes) and
`tests/test_module_session_lifecycle.py` on the engine (setup routing, preview
caching, override routing, return teardown, replacement cleanup, startup failure).

## Phase 3. Strategic map

Run from the SP2 checkout with the engine virtual environment activated.
Supply a local installation via discovery or OPENPOWER_SP2_INSTALL_DIR.
The first gameplay launch automatically converts missing assets. These
PowerShell commands prebuild and audit them independently.

```powershell
$env:PYTHONPATH = "$PWD;$PWD/modules;$PWD/../OpenPower"
$env:OPENPOWER_USER_DATA_DIR = "$env:LOCALAPPDATA/OpenPower"
python -m sp2_importer.map_assets --profile $env:OPENPOWER_USER_DATA_DIR
python scratch/validate_map_geography.py
Set-Location ../OpenPower
$env:PYTHONPATH = "$PWD"
python ../OpenPower-SP2/tests/native_client_smoke.py
```

### BYOD sources and identity

The converter reads the local map/admin indexed multifaces, faces, polygons
and edges. One-based records encode shared oriented edges, multiple faces
and holes. Close rings by node identity, rasterize north-up and draw smaller
faces last on shared boundary pixels. regions.txt supplies independent
administrative labels. The SDK client sp2_background_earth.cpp describes
RegionList.dat and DDS placement. Those selection masks alone miss land.
The table has 2605 slots starting at zero, so Vatican ID 2605 is outside it.
The SDK skips 111 (Antarctica). The converter stitches 72 original 512-pixel
earth color tiles from loose files or sp2.glm in a 12 by 6 grid. Only the
continuous terrain is resized. At 6144 pixels wide region 213 vanished in
rasterization. At 8192 by 4096 all 2604 owned IDs survive.

A versioned digest of source contents selects cache/maps/sp2 beneath the
profile. A staged directory publishes regions.png, terrain.png and metadata.json
together. No Base files, engine cache fallback or fabricated terrain are used.
The engine validates the RGB24 pair. SP2 maps country_id from sp2_territories
to stable colors independently of military occupation and graph nodes.

The former 362 missing territories resulted from interpreting the first header
word as the number of nodes. SDK Server/Source/sp2_unit_mover.cpp reads region
count then vertex count. Both local formats contain IDs 0 through 2605.
The loose graph has 6160 vertices and 311358 extended 16-byte edges. The packed
graph has 6152 vertices and 311330 8-byte edges. Packed region.opt has 62422
edges. Validate adjacency targets as vertex indices and consume the entire
file. The importer retains the full graph. Free Play saves all vertex IDs
and directed links within each domain. The installed loose graph yields
39,222 land links and 108,042 water links. New worlds separately save
82,047 links in each direction between land and sea in `sp2_shore_links`.
The [peaceful](05_military_and_covert.md#peaceful-crossings) and
[wartime](05_military_and_covert.md#wartime-crossings) land orders use
those links. Saves without them retain their previous routes.
A node-only or land-only save
can gain the missing links when every vertex and any saved land links
match the local graph. Existing pending orders keep their waypoints.

The production save covers IDs 1 through 2605 except 111. The stock REGION
database instead contains 1 through 2604 including 111. Import validation
reports the specific Vatican discrepancy. Never renumber the save. The audit
checks exact sets, owners, ocean, Antarctica, Kyiv, Vatican City, London,
Tokyo, Sydney and New York against the engine pixel decoder.

### Native evidence

On Windows the probe runs main([]) with only the engine on PYTHONPATH and a
temporary profile. B hides the authored Budget window. A wheel and right drag change
the camera. A stationary click selects a real region. GPU lookup readback
covers all 2604 regions and 194 owners before and after checkpoint restoration.
The probe checks renderer disposal, a fresh selection and no remaining server
children. No game assets or screenshots should be committed.
