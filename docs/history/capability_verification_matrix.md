# Earlier Free Play verification

> Historical record. See the [current overview](../capability_verification_matrix.md) for release status.

## Earlier evidence, 2026-12-23

The following checks use the local v7 world and temporary profiles. Older
phase headings below identify historical runs only. No campaign, player
adviser or government override is enabled.

| Capability | Evidence | Limit |
| --- | --- | --- |
| [Foreign aid initiatives](free_play_readiness.md#foreign-aid-initiatives) | Installed-world probes cover single-donor requests, offers and a request with two donors. Group consent divides the $12,592,500.34 annual aid equally. A refusal leaves the managed donor paying $9,303,403.62. The three replays match all 31 tables after restore. Native probes cover replies from both sides and an active agreement with an unanswered invitation. An earlier 1,826-day run produced an active request from 128 to 172 and restored all 36 tables. | The controlled fixtures set one or two relationships. The policy checks available funding and leaves the player to answer through Mail. |
| [Donor withdrawal](free_play_readiness.md#donor-withdrawal) | Installed-world treaty 115 loses country 40 as donor after a controlled diplomatic drop. Its annual payment moves from $12,592,500.34 to zero. The restored replay matches 31 tables. The native Mail notice and treaty state survive reload. Synthetic groups cover redistributed dues, budget and rank refusal, and protection for a pending player. | The controlled replay sets one relationship. The membership clock and current budget projections determine when the AI responds. |
| [Trade cash arrows](free_play_readiness.md#bilateral-cash-entry-and-review) | The native trade audit reached $21,000,007 from $7 by holding increase, then verified the value stopped changing after release. Send and withdraw produced two receipts. | 1440 × 900 and 1684 × 1031 with emulated 150% scaling. The deterministic panel test verifies the repeat threshold, preservation of the other side and no extra step on release. |
| [Treaty participant editing](free_play_readiness.md#treaty-text-and-membership) | Native input reached 193 available countries across 13 pages and exercised all six transfer buttons with a scrolled row. Applying removal of the last invitee cleared the draft, kept confirmation disabled and submitted no commands. | The transfer sequence uses one party in the economic aid editor at 1440 × 900. The separate submission scenario verifies an economic partnership receipt. |
| [Roster design inspection](free_play_readiness.md#scrolling-the-unit-list) | The US roster audit sampled 34 double-clicks across 32 pages, with 26 matching equipment names and eight personnel selections. No orders were sent. | 1440 × 900, isolated ImGui input. The first six scenarios were run separately. The native sample complements the all-country adapter check. |
| [Native input audit](../command_verification.md#native-input-audit) | The registry sweep opened 36 windows at 1440 × 900. It discovered and clicked a unique close control in 28 frames, including two windows sharing one ID. No close sent a command. Separate scenarios exercise rates, borders, trade, treaty creation and cell orders with session-specific receipts. | The other eight windows closed through the manager. Exact widget IDs, observed command operations and changed table revisions measure different things. The comparison covers only this batch. |
| [Initial cell training](free_play_readiness.md#initial-cell-training) | All four starting grades, 512 million total, 30 matching tables and globals before the first step and around four activations. Native Veteran creation and mixed-grade group training passed. | Setup prices from the public SDK method. Month conversion and debit timing still need original timed captures. |
| [Scheduled country turns](../spec/06_ai_and_events.md#restoring-scheduled-turns) | Save and load retain the ordered country and fractional day tuples immediately, before a new step can replace them. Invalid pair shapes and types fail at load. | Applies to the SP2 host. |
| [Mission mail and news](free_play_readiness.md#mission-mail-and-news) | 32 combinations of recipient, mission type, outcome and attribution plus rejection, bounded history and visibility checks. A paused native replay opened the recipient result, selected the ready cell and focused the recorded capital without issuing an order. | The incoming event in the native run was a failed mission. The political category remains provisional. |
| [Five years with foreign research decisions](free_play_readiness.md#foreign-research-missions) | All 24 reload checks matched across 1,826 days. The player's cells and private reports stayed under manual control. At the last checkpoint 28 other countries had cells abroad. | Headless replay with 193 administrations. The observed 172 declarations require a future balance review. |
| [Foreign research missions](free_play_readiness.md#foreign-research-missions) | Two administrations initiated missions from the day-zero roster. Ten consecutive daily checks matched all 34 tables, globals and time across a paused reload. Synthetic tests exercise eligibility, grant revocation, incomplete records and rollback. | Only the opt-in administrations initiate orders. Research advantage and reconsideration on arrival are local decisions. |
| [Diplomacy batches](free_play_readiness.md#membership-review-performance) | A year of managed play matched the prior implementation at six complete checkpoints and ten history samples. All 168,489 targets across nine saves matched scalar evaluation. The server commits departures and player notices together. | Three first-year review days were measured without graphics. Later intervals and end-to-end response time require separate measurement. |
| [Managed Greece replay](free_play_readiness.md#five-years-with-greece-under-manual-control) | All 193 foreign administrations ran for 1,826 days. All tables and globals agreed at 21 continuation checks. Manual ratios and tax held from the first sample. | No graphical load in this run. Table estimates exclude process memory. The 133 war records need a later balance review. |
| [Foreign withdrawals](free_play_readiness.md#foreign-withdrawals-and-passage) | A controlled review covered 73 agreements, 2,707 active and four suspended memberships. The natural day-91 review ended allied passage with Turkey. Greece retained manual control. Three non-aid notices and 18 remaining NATO members survived reload, alongside the aid notices from the same review. | OpenPower uses a 90-day interval and deterministic ID order. Other treaty types need separate review. |
| [Paused orders and imported activity](../spec/05_military_and_covert.md#imported-training-and-deployment) | A course ordered on day 344.25 finished on day 374.25 with 33 tables equal across restore. A temporary v7 copy resumed training and deployment with 31 tables equal. Native controls blocked duplicate orders, then allowed capital deployment after promotion. | All nine original saves had empty queues for these two activities. Nonempty records need original samples. |
| [Imported production orders](../spec/05_military_and_covert.md#imported-production-orders) | The late v7 save restored both orders and 541 listings. Native Australia held and cancelled its order, returning 32,044 people once. Both original orders delivered on days 64 and 138 in a separate replay with all 32 tables equal after a partial-delivery restore. | Both original requests were domestic and still preparing. Actual original shipment dates remain unverified. |
| [Production and used-equipment quantities](../spec/native_client.md#order-quantities) | Native input cleared both invalid quotes and accepted three units each. The infantry reserve fell exactly three, then recovered on cancellation. The M113 listing fell from 484 to 481 after one receipt. Foreign production retained the 16-day quote. | One unit remains the initial draft. A used model preview is unavailable. |
| [Recruitment allowance](../spec/02_demographics_and_infra.md#recruitment-allowance) | A 14-day callback without migration matched independently rounded regional contributions in 194 countries. 132 increased, 61 decreased and one stayed level. Generated cases check signed REAL32 rounding. Separate fixtures cover civilian losses in queue order, the last adult and missing allowances. | This isolates the population contribution. The zero floor is local and original saves also include military orders. |
| [Population after orders and losses](../spec/05_military_and_covert.md#population-changes-outside-the-daily-update) | 194 countries, 192,040 recruits returned, 10,476 output checks and 1,650 manual sector checks. All 31 tables matched at each of five daily comparisons after restore. | The sweep invokes the accounting function directly. The saved session stages pending events. Abstract impact fractions and allocation remainders remain local. |
| [Voluntary exit after passage ends](free_play_readiness.md#return-after-passage-ends) | 27 directed route cases and paired regional transfers. Native treaty exit and globe move returned group 1294 to 2354. The restored guest session matched all 28 tables and denied re-entry. | Installed visit staged before player selection. Peaceful land destinations only. Reference protection timing remains unverified. |
| [Country unit list](free_play_readiness.md#scrolling-the-unit-list) | 363 US units reached by wheel input, 36 on sale, final row selected without dispatch. Separate measurements of 75,436 fields per scale found no truncated values after fitting. The production adapter verified selection for all 9,362 rows and the design view for 4,125 country and design pairs. | Original scrolling check at 1280×720. The 125% and 150% display ratios were emulated. The full roster selection sweep exercises the panel handler. Native double-click checks sample rows during scrolling. |
| [Free Play country grants](free_play_readiness.md#free-play-country-grants) | All 194 active player choices retained exclusive control through launch, suspension and restart. Fifteen extra-grant cases were rejected on both restore and mode change. | Server sessions from copies of one local day-zero import. The selection sweep does not advance time. |
| [Foreign battle decisions](free_play_readiness.md#foreign-battle-decisions) | 400 type pairs, 23,400 cross-country fleet pairs and 50,020 composition comparisons. A managed defender chose retreat on day 3 and exited on day 6. All 31 tables matched through three reloads with management on and off. | Staged contact. Only confirmed zero efficiency triggers this policy. Original AI decisions unverified. |
| [Counterattack with and without allies](free_play_readiness.md#counterattack-with-and-without-allies) | Greece recovered region 878 in both branches. Two Greek fleets engaged in the bilateral case. Two allied fleets made contact on days 31 and 46 after a fresh declaration. | Installed map and local controller schedule. The bilateral branch starts in a staged war. |
| [Coalition fleet withdrawal](free_play_readiness.md#coalition-fleet-withdrawal) | A reinforcement left on day 52 while two encounters stayed active. All 32 tables matched after withdrawal and on each of three days following legacy contact repair. 100 generated roster cases. | Controller-authorized retreat staged by the test. No independent reference replay. |
| [Peace during movement](free_play_readiness.md#peace-during-movement) | 466 first attacks cancelled across 621 directed border cases. Paused redeclaration, at-sea interception, overlapping wars and rollback covered. All 31 tables matched eight days after peace. | Staged settlement. Exact reference timing unverified. |
| [Internal law reports](../spec/04_politics_and_diplomacy.md#internal-law-reports) | 194 active countries, 1,746 law changes, 388 group changes and 29 matching tables after five days. Native Event_Log checks cover save, load, filtering and camera navigation. | One language and religion per country in the installed-world sweep. All status pairs have synthetic coverage. Independent numerical equivalence remains open. |
| [Party status](free_play_readiness.md#party-status-and-ratings) | 1,078 opposition parties exercised in both directions, 173 protected or incomplete cases, 28 matching tables across a five-day continuation and native checks at three scales. | No government replacement or inferred leadership. The legalize-first batch order is local. |
| [Migration permissions](free_play_readiness.md#border-policy-and-reactions) | Both authoritative paths checked across 194 actors and all 37,442 directed comparisons. Four native Apply actions at each of three scales confirmed country, relation and event snapshots. | Country 194 can change immigration only in the installed day-zero fixture. Government recovery remains unavailable. |
| [Regional handovers](free_play_readiness.md#regional-ownership-in-event_log) | The two public reports for regions 2 and 50 survived reload and native filtering and focused each region. The 41 single-region swaps reported 82 handovers alongside 82 capital changes. The 185-day annexation replay matched before and after reload. | The political category is a presentation choice. In-flight route protection remains open. |
| [Restarting foreign administrations](../spec/06_ai_and_events.md#suspending-foreign-administrations) | `python -m pytest -qs tests/managed_world.py -k stopped` checked 193 administrations after 30 enabled days, 30 disabled days and a partial day. The live and restored branches matched on all 29 tables after another day. `tests/test_country_management.py` also covers missed monthly slots, rejected tax decisions and malformed history. | Paused session command. Legacy stopped saves have no fiscal history to recover. |
| Settings and autosave | 61 matching Options_Window paths. Native 1280 × 720 at 100%, emulated 125% and 150% confirmed local names, owner-only AI level changes, unchanged grants, an automatic receipt and a paused restore via the picker. Server tests protect F3, manual and recovery slots. | Controlled elapsed time. Physical HiDPI, audio and original graphics detail remain open. |
| [Managed five-year replay with naval reserves](free_play_readiness.md#five-years-with-third-country-reactions) | 193 controllers reached day 1,826 with 24 matching continuations. Of 24 wars, 23 ended. Two runs matched across 34 tables. The fleet audit reconciled 16 deliveries, 26 transfers and 1,328 losses in 35 sea battles by owner and design. | One installed trajectory. Aggregate losses by side cannot establish the owner of a lost ship in a coalition. |
| [Picking overlapping flags](free_play_readiness.md#fleet-check) | 194 inspected countries, 1,591 groups, 21,438 successful center lookups across five camera distances and two sizes. The native two-battle scene matched 266 in-frame centers, then selected and withdrew from the second encounter. | Geometry excludes HUD interception. At saturation the bounded search can leave flags overlapping. |
| [Selecting simultaneous battles](free_play_readiness.md#fleet-check) | Native 1280 × 720, two Albanian fleets against two different coalition members. Both full battle labels were clear of current unit markers, badges and the selection card. A retreat in the second encounter affected fleet 1464 only. | The fallback uses screen distance and keeps the contact location. A completely occupied viewport can still force overlap. |
| [Globe menu and battle controls](free_play_readiness.md#fleet-check) | Native 1280 × 720 at 100%, emulated 125% and 150%. Selected Cereals in the third-level menu, checked colors and legend, reopened the same target, attacked, closed and reopened the battle, then confirmed retreat via receipt and positions. | At 150% the submenu can cover the root. Reopen the target after changing modes. Physical HiDPI remains unverified. |
| [Globe unit composition](free_play_readiness.md#fleet-check) | 194 inspections, 1,591 groups and 1,353 mixed rosters. Fleet 1463 displays nine naval units. The two-encounter check found no counter overlapping a flag, the selected plate or another counter. | A group with incomplete category links has no breakdown. Labels wait for adjacent space. Flags themselves may overlap. |
| [Reserve map deployment](../spec/05_military_and_covert.md#player-reserve-deployment-on-the-map) | Native drag and server receipt, all 41 initial naval reserve stacks, Australian deployment and US production through sailing after restore. | Controlled coast is an approximation. Automatic ballistic submarine loadouts remain open. |
| [Command matrix](../command_verification.md) | All 59 recognized operations had a successful replay and an observed refusal. 1,373 examples passed the multiprocessing serialization check, including 1,263 also reconstructed through the pending-command JSON decoder. An installed engine checkpoint test covers the previously failing queued budget payload. | Test-process replays cover command shapes and resulting state. The decoder check does not authorize new controller actions or prove native UI coverage. |
| Foreign controller queue | The fast suite generates 89 objective and operation pairs across all eight registered objectives. Each case checks wrong-country submission, JSON restoration, revocation, substitution of the human principal or country, and one delivery after three elapsed intervals. | Checks grants and queue consumption. A queued order still needs domain validation. Independent decision-making requires separate scenarios. |
| [Used-equipment inventory](../spec/05_military_and_covert.md#imported-sale-listings) | Seven v7 captures contain 540 listings. The last contains 541. A partial purchase and subsequent buyout matched across 27 tables after restore. In the native 1280×720 client a single M113 purchase reduced the Australian lot from 484 to 483. | The queue records are traversed for alignment. In-flight foreign orders in later BYOD captures and the 3D model preview remain open. |
| [Managed reserve deployment](../spec/05_military_and_covert.md#managed-reserve-deployment) | Following a controlled purchase country 9 deployed unit 17 in region 115 without a player deployment order. Both branches finished from the same in-flight checkpoint with 27 identical tables. Synthetic cases cover missing grants, legacy inventories, country turns, lost territory and reinforcement of a larger army. | New v7 imports with explicit foreign management. For ships see the next row. |
| [Managed naval deployment](free_play_readiness.md#managed-naval-reserves-and-procurement) | All 40 foreign stacks reached 35 fleets in 18 days. Australia retained its reserve. Three reinforcements joined existing fleets. A separate paired conflict produced five used and three new ships at sea by day 40. | The first test withdraws all naval listings through seller commands. Existing bilateral wars and new declarations are checked separately. The coalition case delivered five new ships, two into parked fleet 1529. Exact location eligibility and source random draws remain open. |
| [Foreign declarations](free_play_readiness.md#foreign-declaration-check) | From the installed world three autonomous declarations occurred by day 104, including one against the player. All 31 tables, time and globals matched through day 109 after a partial-day save. An attempted foreign impersonation was rejected. A 386-case installed sweep covered both sides of the decision threshold for 193 administrations. The native Mail and War List check confirmed a single player reply. | [Scheduled decisions](../spec/06_ai_and_events.md#foreign-declarations) require opt-in. Joint declarations, consent, exclusion of the player and rollback on missing authority have separate controlled fixtures. |
| [Third-country reactions](../spec/05_military_and_covert.md#third-country-response-to-war) | One target per attacker across all 194 countries. All 37,056 observable reactions agreed exactly with the scalar SDK calculation. Saving and loading retained the table. | 192 observations with no known leader kept their original relations. Independent game replay remains open. |
| [Immediate and delayed defensive entry](../spec/06_ai_and_events.md#defensive-participation) | The US attracted 21 volunteers including Canada immediately. For target 80, Canada entered on day three only after a second conflict. The restored and uninterrupted branches matched time, globals and 31 tables daily for 20 days. | Player declarations. The 18 late entrants decided on their own turns. The first branch also rejected a duplicate declaration against a new opponent. |
| [Passage for co-defenders](../spec/06_ai_and_events.md#passage-for-co-defenders) | The Bahamas invited the US after a staged Greek declaration and manual US entry. Native Mail and treaty details accepted and refused treaty 116 from the same checkpoint. Both answers survived F3, F10 and restore. The accepted branch matched 29 tables daily until the next Bahamian turn 16 days later. No new prompt followed refusal. | Each of 193 foreign principals also faced an isolated conflict. There were 133 pending US invitations and 60 cases without a prompt. Of 189 eligible foreign guests chosen by affinity, one accepted and 188 declined. The test arranges the coalitions. It does not estimate real-world frequencies. |
| Coalition relief through a partner | On a directed map, the only corridor crossed the partner's territory. With the treaty in force a field group crossed the border and restored the partner's military control. Refusal and revocation before crossing prevented entry. | Controlled three-country fixture in `tests/test_field_defense.py`. The host and guest had foreign grants. This does not establish the timing of a relief operation on the installed map. |
| [Player design editor](../spec/native_client.md#player-unit-designs) | Minimum requirements matched the opening permissions for all 3,686 country/type pairs, with 605 available. The installed US session created, ordered and cancelled all 19 editable types and rejected 95 invalid requests. A new vehicle reached reserve on day 16. All 30 tables matched daily after a mid-day reload. The Argentina native test opened and cancelled a draft, entered a name, set six levels, registered the model and ordered it in Production. | One native type exercised. Model parts, textures and 3D preview remain open. |
| [Wartime equipment orders](../spec/06_ai_and_events.md#wartime-equipment-orders) | In 193 isolated day-zero conflicts with the US, 42 administrations bought listed stock, 14 ordered existing domestic models, 3 commissioned new air designs and 134 submitted no order. All 59 orders passed the server handler. Three installed scenarios exercised used equipment, local production with and without an upgrade, and an Italian export. All 32 tables matched daily through deployment after reload. | Declarations and early peace were staged. The control locked one air technology and the export case withdrew 56 type-8 offers. Ground design creation has synthetic coverage. The paired control without coastal metadata reproduces the earlier 58 purchases. Seven used and five domestic orders in the updated world were naval. |
| Wartime recall | From the same checkpoint, continued war triggered three Australian recalls including naval unit 9100 while peace kept all 540 offers. All 29 tables matched across the replayed war branch. Player listings stayed on the market. | The war declaration and early settlement were scenario inputs. Coalition members and autonomous war initiation are outside this test. |
| Mixed unit selection | 64 unit-list pairs and 36 reserve pairs passed. Native tests confirmed cancellation, one grouped training receipt, mixed durations and exclusion of a training unit from capital deployment. | Ground and air deployment to the capital. Deployment, sale and disbanding use individual orders. |
| Free Play against eight original USA saves | All eight fields across 194 countries matched at import. By day 344.25 the relative cash errors reached 13.30% without and 16.03% with foreign management. GDP errors were 4.74% and 4.58%. | [Session comparison](treasury_and_diplomacy.md#free-play-against-the-eight-usa-captures). Unknown player actions and event timing prevent a deterministic replay. |
| Recovery after debt repayment | Country 58 reopened infrastructure at 2.672%. Both runs matched all 28 tables after restore. A fresh 1,826-day run kept 104 lines at zero in 49 countries with 44 interim orders. | [Paired year six](treasury_and_diplomacy.md#reopening-after-debt-repayment). The 208 low funding lines in the continuation still need attention. |
| Delivery estimates | 120 generated cases checked against daily allocation. Native domestic order showed 11 days, N/A on hold and 11 after release. Foreign purchase showed 16. Two restored deliveries matched the forecasts of 16 and 26 days with 28 and 29 matching tables. | `tests/test_production_timing.py`, `tests/production_procurement.py` and `OPENPOWER_NATIVE_FACTORY=domestic` or `1` with movement-only smoke. Assumes fixed capacity and no new orders. |
| Public commodity orders | Hypothesis checks the SDK two-pass order against an independent scalar calculation. On installed data with country 13 under manual control, 32 managed countries had 432 and 430 constrained purchases over the first two markets. The player retained an order for 12,345,678 units. All 27 tables matched daily for 18 days after restore. | `tests/test_public_trade.py` and `tests/production_public_trade.py`. Program cost assumptions and gross import accounting still affect budgets. |
| Economic ranking and automatic orders | The installed 20-day probe checked 22 ranking passes. Private and consumption-matching requests refresh at market opening, scheduled synchronization and investment. Shuffled rows test manual and inactive order preservation. | [Live comparison](treasury_and_diplomacy.md#order-timing-through-day-344) still shows different requests and fiscal results at day 344.25. |
| Credited imports and matched deliveries | Per-supplier credits reduced absolute import and trade receipt errors in all eight [fixed-order comparisons](treasury_and_diplomacy.md#import-credit-replay). Hypothesis checks quantities, rates and private capacity against a scalar calculation. Endurance checks gross conservation independently. | In a full day-zero replay, annual trade receipt error rose at day 344.25. Rates of 100% or more have an explicit safety bound. |
| Commodity trade and supply | A US embargo reduced Indian imports in the installed world. Repeal before settlement matched the control. Restoring the active restriction reproduced all 27 tables. Native 1280×720 showed the local two-part Resources picture, market share and available supply before and after investment. | [Settlement rules](../spec/03_economy_and_budget.md#market-access-and-available-supply) conserve gross quantities. The source treaty hash order is unknown. |
| Interim service recovery | Starting from one five-year checkpoint, two independent one-year branches produced 129 and 110 unfunded lines respectively. Both branches matched across a 30-day restore, including all 28 tables. | [Paired continuation](treasury_and_diplomacy.md#reopening-between-annual-reviews). Both endpoints had 215 lines at or below 5%. |
| Managed session from day zero | 193 administrations completed 1,826 days with 1,252 accepted fiscal orders, 40 interim reopenings and 24 continuation checks. No fiscal rejection. | [Outcome and tradeoffs](treasury_and_diplomacy.md#five-years-with-early-service-recovery). The earlier build had 58 countries with service gaps, the revised one 53. Debt rose by 6.883 billion relative to the earlier endpoint. |
| Fiscal retry persistence | A rejected income-tax action waited 720 days across a production-adapter checkpoint. The program bound stayed at 360 days. Each bound plus one minute was rejected. | Synthetic state, `tests/test_country_management.py` and `tests/test_budget_review.py`. |
| Managed session with current IMF eligibility before interim recovery | The same 1,826-day fixture with country 1 under manual control passed 24 restore comparisons with 74 active development agreements and 15 economic partnerships. Singapore's proposal stayed pending. | [Matched runs](treasury_and_diplomacy.md#matched-managed-runs-with-current-imf-needs) show 58 foreign countries with service gaps. Healthcare and education were unfunded in more countries than before. |
| Long managed session with partnerships before the IMF revision | `OPENPOWER_MANAGED_DAYS=1826` with `tests/managed_world.py` verified 24 restore branches, 193 foreign governments, 88 active new partnerships and one economic invitation pending for the player. Twelve governments were active in both new partnership types. | [Five-year results](treasury_and_diplomacy.md#five-years-with-economic-partnerships). Headless production adapter, one player country and one installation. Debt and service gaps remain. |
| Partnership costs before signing | `test_partnership_budget.py` covers competing offers, voluntary entry, both orderings, refusal, exact funding and prior settlement. Restoring the US invitation reproduced the same projections. The forecast for Luxembourg was within one cent of the server's same-day cost difference. | [Shared annual capacity](../spec/06_ai_and_events.md#annual-capacity-for-partnerships) covers voluntary initiatives. The tests do not establish the behavior of the original planner, future solvency or pricing under pressure. |
| Economic offers | `production_economic_cooperation.py` compares Luxembourg's production and dues after US acceptance and refusal on the same world. Native Mail → Treaty Details preserved each reply after reloading and left the Kuwaiti offer untouched. | [Selection and consent](../spec/06_ai_and_events.md#economic-partnership-proposals) cover a bilateral proposal. Further comparisons are needed across sponsors and settlements. |
| Voluntary public membership | `production_membership.py` observed Monaco joining EFTA on day 91. Its dues and imports changed by day 97. All 27 tables matched after a partial-day restore. `test_open_membership.py` covers market, economic and research thresholds, authority, war, costs and save cursors. | [Eligibility and policy](../spec/06_ai_and_events.md#joining-public-partnerships) restrict voluntary entry to managed foreign countries. Public economic and research entry have synthetic coverage. The matched market comparison does not validate long-term balance. |
| Managed partnerships | 49 US offers across seven categories and seven governments. The first daily review answered 32 and the second answered 17. The 14.4 rerun reproduced all 30 tables after two reloads with 22 acceptances and 27 refusals. See the [expense comparison](free_play_readiness.md#treaty-replies-and-bilateral-history). Native Albania → Spain through Quick Treaty displayed budget refusals for research and weapon trade in Mail. | [Proposal rules](../spec/06_ai_and_events.md#replies-to-player-partnerships). The procurement replay removed prior NATO access through a US withdrawal. The synthetic pair also checks withdrawal from the new agreement. Foreign management remains opt-in. |
| Bilateral history | Day-zero samples survived two weekly shifts in the independent day-15 save. The long capture displayed 20 points in the installed graph at 1280×720. | [Empty source entries](../spec/04_politics_and_diplomacy.md#bilateral-history) stay unknown. |
| Grouped cell orders | Native Ctrl-selection prepared, cancelled and trained two cells. One confirmation started both training timers. `production_cells.py` restored a two-cell mission before and after execution, matching all 27 tables, RNG and both reports. `test_cell_groups.py` compares individual orders and full rollback after rejection. | [Common destination, outcome limit and remaining UI checks](../spec/05_military_and_covert.md#interactive-covert-operations). A separate native replay deployed two cells and restored preparation on pause. Closing A’s failed report revealed B’s capture. Mixed initial grades still need a native check. |
| Cell missions | Native 1280×720. Afghanistan assigned Cell A to Albania, prepared a mission, saved and reloaded on pause, then received a failed outcome. On a separate US production replay the successful civilian mission raised cereal output. Both before and after execution the restored branch matched all 27 tables, outcome history and order RNG. | [Mission scope and outstanding checks](../spec/05_military_and_covert.md#interactive-covert-operations). The mission outcome is distinct from command acceptance. |
| Autonomous development | On day one Kuwait invited the human United States. The 1280×720 client displayed the projected annual share. Both responses survived F3, F10 and reload. A replay from 1,200 banked minutes matched 25 tables through day eight and preserved grants. | [Selection and safeguards](../spec/06_ai_and_events.md#development-partnerships). One installed world. No evidence of broad diplomatic strategy. |
| Research funding | On day one Austrian ground speed grew from 4.00013161 to 4.00114978 with ESA participation, 4.00091311 after withdrawal and stayed at 4.00013161 at zero budget. Restored funding resumed progress. All 25 tables matched on replay. | [Cost and projection](../spec/05_military_and_covert.md#research-funding-and-partnerships). The window-independent rescaling rule is a model choice. |
| [Strategic reserve delivery](free_play_readiness.md#strategic-reserve-delivery) | Day 55 delivery. Map deployment and restore matched on all 30 tables over three days. Native capital deployment raised the displayed count from 1,071 to 1,072 and survived F3, F10 and reload. | Strategic upkeep uses design price as an estimate. Imported locations and submarine provisioning remain unverified. |
| Strategic inventory and globe | Eight local v7 captures each resolved 4,416 records and 12 carrier links. All 25 tables matched continuously through day 7 after restore. The native overlay matched all 2,604 GPU entries, six legend rows and a foreign flag click. | `tests/production_strategic_inventory.py` and `tests/test_strategic_inventory.py`. [Relative strength estimate](../spec/05_military_and_covert.md#strategic-inventory). No launch readiness claim. |
| Resource investment | Five increments across the first, middle and final resource slots, occupied output, foreign actor rejection, rollback and stale quote tests. In the local v7 world 27 market shares per country were checked. All 27 tables matched at load and after 16 days. In a native run, investing 5% raised the cereal production share from 0.175585% to 0.184348%. Both round to 0.18% in the window. | `tests/test_production_increase.py` and `tests/production_increase_replay.py`. [OpenPower cost estimate](../spec/03_economy_and_budget.md#player-investment-in-production) pending original quotes. |
| Empire | In a paused 1280×720 session Albania inspected Spain through Aragon and chose Denmark in the allied list. Both overlays matched 2,604 GPU entries including alpha, with no server order or player change. The renderer reserves alpha 255 for selection, so normal tiles use 200 and neutral tiles use 0. | The installed case showed three colors. Separate fixtures cover enemies, access, partial control and missing observations. Regional timers select the two pending annexation colors. |
| Split and move | At 1280×720 group 7 was deselected, selected again and split after cancelling an earlier draft. Of twelve vehicles, nine stayed and three moved with 240 HP to group 1820. A click on its stacked marker sent that group from region 53 through 50, 73 and 55 to 71. The new location survived both setup and in-game reload. The original group stayed parked in 53. | One live manual split. No country administration enabled. |
| Group split | In the installed v7 world an equal split of group 7 preserved 7,303 units and 64,915 HP by design and training. The Ready detachment increased the annual upkeep quote by 14,491,289.27. A replay was rejected without changing any table. All 25 tables matched after restore on days 0, 1 and 7. | `tests/production_split.py` covers a parked land group. Full stacks keep their ID. Partial transfers with attached missiles are unavailable. |
| Group roster selection | Double-clicking group 7 opened its roster. Ctrl toggled units 41 and 44. Both stayed selected after sorting. Listing, unlisting, training and disbanding produced eight executed receipts. Disbanding removed both training orders. | Each unit is a separate command. A rejected order leaves accepted orders intact. Only eligible equipment can be listed from a mixed selection. |
| Training continuation | In the installed world units 32 and 41 cost 5,217,000 to train together. Duplicate and stale selections were rejected without changing tables. After a day 29 restore, all 29 tables matched the uninterrupted run on days 30, 59 and 60. | Two initial training levels in one country. |
| Unit list | `tests/production_inventory.py` reconciled 9,362 IDs and quantities from 174 owners, with 19 distinct types and finite positive base quotes. The GML audit checks nine child rectangles in frmUnitListItem. Group 7 showed nine rows. Sorting quantity placed 3,474 first and 1 last. Infantry left units 32, 29 and 35. MIL restored other groups. | The installed check covers the starting roster. Eight sort keys, omitted rows, quote multipliers, equipment inspection and session isolation have fixture coverage. Ctrl-selection and double-click activation are covered separately below. |
| Selected group menu | At 1280×720, right-click group 7 where its marker overlaps region 1370. Change status → Ready returned four days. Park cancelled it. Fortify returned six days. The snapshot passed through Ready and reached Fortified at the original position. | Native single selection. Fixtures cover multi-selection and exclusion of terrain orders. |
| Imported forces | `tests/reference_unit_counts.py` checks eight captures. With decoded quantities the first military rank refresh matches 172 of 194 saved ranks, up from 17. Agreements 10 and 60 retain their members. | Four existing side A suspensions remain. No conversion of mixed legacy checkpoints. See [strength and upkeep](../spec/05_military_and_covert.md#imported-unit-strength). |
| Geographic and GDP Growth | Native picking survived removal of the political tint on 2,604 territories. The GDP Growth overlay updated during play. `tests/production_economy.py` checked 239 observations across 194 countries against the previous scheduled GDP. | Tests verify the displayed calculation. Historical saves can span several observations. |
| Country and party display | The country information fixture switches from 4.1% births and 1.7% deaths to 1.2% births and unavailable deaths. Across eight local captures, compare the laws list with the SDK filter for all 194 countries. Six single-party countries had incumbents in seven captures and seven in the last capture. | Country information has no custom roster menu. The protocol's in-power status is a presentation rule only. No modified party records, new election rules or government transitions. |
| Fiscal input size | `OPENPOWER_NATIVE_RATES_ONLY=1` verifies both editable rectangles relative to the inherited exit. A 1280×720 framebuffer at 100%, 1600×900 at emulated 125% and 1684×1031 at emulated 150% all produced 46 × 16 logical pixels. The Apply receipt and return to budget passed at each scale. | The OS constrained the requested 1920×1080 window at 150%. No physical HiDPI certification. |
| Fiscal controls | At 1280×720 apply interest and tax together in Economic_Health_Window, reopen it through Budget_Window, step tax again and close via btnExit. Set education, infrastructure, IMF and propaganda to 50%. Approval moved from 0.06620823 to 0.08491353. Save via the system bar and restore tax 0.137297333, interest, approval, receipts, cash, four allocations and all 193 player relations. | The draft left authoritative values unchanged. The test checks the approval multiplier, order and bounds on the receipt snapshot. |
| Funding reactions | `tests/test_budget_effects.py` verifies all ten programs, reversals of edit order at the bounds, missing pairs, rejection after a valid edit, unchanged values and scheduled dispatch. `tests/production_funding.py` set IMF and infrastructure to 100% and propaganda to zero on day 15. All 193 player pairs matched. Approval moved from 0.09079088 to 0.11348860. The first cash difference was −39.109 million. | All 25 tables agreed after restoring 240 pending minutes and advancing through the next settlement. One installed scenario. The [cost basis](../spec/03_economy_and_budget.md#funding-decisions) remains an assumption. |
| Original controls | `tests/audit_ui_layouts.py` compares 92 installed template trees and nine nested row templates. `tests/audit_panel_controls.py` audits 36 registered views including a migration alias. The 1280×720 default run recorded 184 actions and restored a paused clock at minute 11,849 plus 1,080 pending. | Six registered views lack a confirmed direct template. Registration and geometry checks alone do not certify every action. |
| Regional import | `tests/production_economy.py` reconciles tourism to a cent for all 194 countries across eight files. All 5,238 output cells reconcile on day zero and in the file labelled 60. | Counts differing by more than a cent for files labelled 15, 20, 30, 90, 100 and 375 were 4,086, 179, 4,050, 3,900, 104 and 129. Import evidence only. |
| Treaty import | `tests/production_treaties.py` checks 114 initial agreements against 218 GDB conditions, the saved annual fees and every active membership. All 114 remain active on day one. Military ranks 39→54 and 93→104 exceed the respective limits of 50 and 100. | Initial candidate lists still differ for 31 country/agreement pairs. No automatic reinterpretation of old checkpoints. |
| Regional callbacks | Fixtures check the 27 raw volumes, local population losses, occupation, liberation, war, growth thresholds, funding, event persistence and settlement. The independent day-344.25 annual tourism direction matches in 186 of 194 countries. | Total absolute tourism error is 0.569 billion. Old checkpoints lack raw production. |
| IMF eligibility | `tests/reference_imf.py` matched 498 of 523 positive or zero observations against 217 with cached totals. `production_economy.py` confirms a live tax increase changes the grant and the restored cash posting. | [Current eligibility](treasury_and_diplomacy.md#current-imf-eligibility) uses an estimated average funding level. The original average-cost methods are unavailable. |
| Foreign aid | Day 16 annualized aid paid and received agrees to a cent. The eight-capture rerun reached day 344.25. | The independent final treasury exceeds observed cash by 808.994 billion. See [comparison](treasury_and_diplomacy.md#current-imf-eligibility). |
| Tax and interest | The native budget probe checks the draft, receipt, immediate annual tax and approval, unchanged cash and exact restoration. `tests/production_economy.py` compares a 45% tax to an unchanged branch and advances a restored save to first settlement. | The first cash difference was +14.455 million for country 1. Debt service uses the widened 10% constant. Policy rates affect the next health calculation. |
| National indicators | The most recent country callback in each of eight stock v7 captures matches the GDP, tax and demand identities, regional population and weighted infrastructure, telecom and economic health. | These identities do not hold simultaneously for every earlier country. Preserve cached values between scheduled turns. |
| Globe | Native 1280×720 readback checks 2,604 territory colors for 194 political owners. Selecting a legend row changes camera and inspection while preserving the player. | Density requires AREA_WATER and four land classes. Zero land area is excluded. |
| Resource Production submenu | Native selection of Cereals and Market and advertising through three menu levels changed the legend and matched all 2,604 GPU colors. The second opening marked the first selection. Fixtures select all 27 IDs, including occupied regions and approval-based production. | Two of 27 choices exercised by native clicks. No new panel. |
| Tourism funding | In a country 6 game the player set zero and full funding. Only the latter had annual receipts of 33.700 million and 1.336 million more cash after the first settlement. All tables matched after restoration and different step partitions. | The result is specific to a region already above the SDK threshold. |
| Free Play economic events | Free Play reads the nine installed economic event probabilities. In `tests/production_events.py` the first event was a bountiful harvest in region 76 at game hour 394. Restoring before and after it matched all 25 tables, the event log and the clock across 100 ms and 600 ms inputs. | One local v7 opening. The module's per-hour stream differs from the original RNG. New worlds only. |
| Event effects | `tests/test_economic_events.py` covers treaty overlap, excluded treaty types, debt, the production floor, zero supply, crop and livestock effects, discovery thresholds, fixed wealth, wrong owner rejection, batch splitting and stable filtered selection. | Economic events only. The long world and pilot fixtures omit the installed regional probabilities. |
| Event_Log | A native 1280×720 run filtered a populated feed, restored a checkpoint and later selected the Andorra harvest. Go to event moved the camera from −2.0944 to −4.7386 radians of yaw. The actor remained country 2 and the receipt count stayed fixed. The local GML audit compares lstEventLogItem and all five fields, including inherited flag and code coordinates. | Regional event coverage. The fixture covers absent coordinates and hidden selections. Player receipts without a location cannot move the camera. |
| [Constitutional news](free_play_readiness.md#constitutional-news) | `OPENPOWER_NATIVE_EVENTS_ONLY=constitution` with the movement smoke verifies the capital selector, two orders, three news rows and historical camera targets after quick reload. | `tests/test_constitution_news.py` checks authority, rollback, ordering and filters. `tests/production_trade_mail.py` checks the public old and new capital IDs and coordinates for all 82 changes in 41 single-region swaps. |
| [Public country news](free_play_readiness.md#public-news-check) | At 1280 × 720 a player in Pakistan filtered a third-country declaration and focused the US capital. From Albania, a restored Panamanian election focused Panama's capital and identified the winning party. Neither inspection changed the selected region, principal or receipt count. | [Public war reports](../spec/05_military_and_covert.md#public-war-reports) have separate coverage for coalition entry, concurrent wars, private replies, missing locations and history bounds. Ceasefires were checked in saved worlds and synthetic fixtures. |
| Roster expense isolation | Two Albanian training orders and completions, a four-unit sale and a domestic delivery adjusted only the affected quantities. The live and restored branches matched. A 234-day conflict preserved other owners' annual upkeep. Country 55 recovered its original quote after listing, saving, restoring and withdrawing a unit. | [Scope and residuals](../spec/05_military_and_covert.md#annual-roster-expenses). The zero floor and carried difference are local safeguards for low imported quotes. |
| Fleet movement | Native 1280×720, Albania 1463. Move set two legs, drag replaced them with three. The server reached vertex 3916. A separate four-leg run resumed mid-route with 29 matching tables and subsequently merged into fleet 1464. | `tests/production_naval.py`, `tests/test_naval_routes.py` and the [native fleet check](free_play_readiness.md#fleet-check). Exact travel times remain open. |
| Mid-leg fleet contact | Greece 1529 crossed within range of Libya 1553 on day 7 while sailing to water vertex 4218. A day-6 restore matched 31 tables at contact. With no war the same movement reached 4218 on day 8. The geometric sweep covered 108,042 directed water links with three time splits per link, including 19,940 date-line crossings and four 180-degree ties. | [Fleet contact](../spec/05_military_and_covert.md#fleet-contact). This sweep tests opposing equal-duration tracks. Synthetic cases add off-center meetings, staggered movement, peace and reinforcement. It does not simulate 108,042 battles. |
| Managed fleet response | In a bilateral fixture Italy sent both fleets. A fresh declaration brought 18 volunteers. Fleets 1477 and 1491 committed first, and 1609 reinforced one battle. | [Fleet check](free_play_readiness.md#fleet-check). Matched 32 tables at day 60. Target order follows SDK evidence. The cost estimate and readiness accounting need independent observation. |
| Bombard region | Native 1280×720. One selected fleet, one receipt and a later region update. In the installed run fleet 1619 arrived on day 8 and affected region 1338 on day 9. Peace and cancellation prevented damage. Restores matched 29 tables and globals. The matrix recorded seven replays and 39 refusals. | [Offshore orders](../spec/05_military_and_covert.md#offshore-orders). Nearest listed site and matching control are module choices. |
| Managed coastal order | With a server-staged war, the US selected region 220 on day 16 and arrived on day 28. The day-29 effect was compared to cancellation on arrival. No duplicate order on day 32. After restore, 30 tables and globals matched through day 33. | [Fleet check](free_play_readiness.md#fleet-check). This fixture exercises foreign management during a war. See the separate [declaration check](free_play_readiness.md#foreign-declaration-check). |
| Fleet Attack | Native 1280×720. Group 1463 attacked fleet 1543 from the globe and used Retreat in Battle_Window. The installed session entered combat on day 24. Two branches matched all 32 tables after withdrawal on day 73. | [Fleet contact](../spec/05_military_and_covert.md#fleet-contact). Tests isolate two simultaneous encounters, reinforcements, peace and a lost target. The original sampling cadence remains unverified. |
| Group movement | Native Move for country 2, group 7. The queued order in 53 passed through 50, 73 and 55 to 71. The client observed each stop and cleared waypoints. `tests/production_movement.py` compares every table after restoring during parked preparation and again after a save in 50 with 240 pending minutes. The second restore forbids installation discovery. | This replay stays on land. One day per region is provisional. |
| [Peaceful crossings](free_play_readiness.md#peaceful-crossings) | Independent capital reachability agreed for 1,095 groups including 55 crossings. Native Move took group 1323 from England to Northern Ireland. A save between Wales and Northern Ireland matched all 29 tables at landfall. Synthetic coverage includes 64 direction combinations, access loss, war, cancellation and both withdrawal paths. | Prefers land. The group remains on its last land position until arrival. Exact speed remains open. |
| [Wartime crossings](free_play_readiness.md#wartime-crossings) | Native Move and attack confirmation led to combat in 1032. Interrupted and uninterrupted worlds matched across 32 tables. The fleet valuation check classified 22 English groups, including three denials with no mutation. | Pairwise separation follows SDK code. Compare group value, multi-selection and interception with a reference replay. |
| Multiple groups | One earth-menu Move issued individually identified orders for groups 6 and 7. The native test added, removed and restored group 6 with Shift and Ctrl. Both groups stayed parked for four days. Group 6 followed 52 → 63 → 54 → 73 → 55 → 71. | One country, two paths and one shared destination. The two-day military dictatorship delay has a fixture check. |
| Earth Merge | Native marker click, order, receipt and retired selection checked for group 7 → 6, four days of readiness and route 53 → 72 → 52. All 18 IDs reached group 6. The production restore test compared every table across split and uninterrupted time. | Land groups only. Fixtures cover simultaneous arrivals, lost receivers, refusal, cancellation and a disconnected same-region destination. |
| Simultaneous contact | Arrival and departure fixtures in both group row orders, local reinforcement, coalition defenders, loss of a route in contact, vacant territory and recovery after the occupier leaves. | [Rules and boundaries](../spec/05_military_and_covert.md#contact-and-military-control). The test uses regional contact. Coordinate range across regions remains open. |
| [Factory capacity interruption](free_play_readiness.md#interrupted-production) | `tests/test_production_timing.py` covers actual export deliveries at zero and fractional capacity and recovery of partial work. `tests/production_procurement.py` matched 29 tables after a controlled interruption and on-disk restore. | The interruption uses explicit producer inputs. The two separate full-session deliveries matched the 16- and 26-day forecasts. |
| [Land reinforcements and capital loss](free_play_readiness.md#reinforcements-after-a-change-of-orders-or-capital) | `tests/test_land_reinforcement.py` exercises queued and cancelled departures, ineligible receivers, loss of the final region and a later foreign retry across an in-memory restore. | `tests/production_reserve_drop.py` checks both row orders for all 2,605 land regions. The exact regional capital coordinates used by the original game remain unverified. |
| Globe movement denials | [Native day-zero check](free_play_readiness.md#movement-denials) for one and two groups. Server refusal text reached Unit_Movement_Denial. Cancel and close sent no order. | `tests/test_movement_denial.py` covers late, duplicate, mixed, historical and unrelated replies. Fleet and merge refusals still need a native run. |
| Globe group gestures | Native 1280×720. Right drag rotated without opening a menu. Forward, Ctrl and reverse Shift boxes selected groups 5–7. Right-click cancelled the box and pending move. A drag to region 71 produced three receipts and three arrivals. Their snapshots matched after setup and in-game reload. Each flag was picked separately at camera distances 2.60, 1.78 and 1.15. | `OPENPOWER_NATIVE_DRAG=1` with the movement smoke. On a separate neutral drop to 1370 the player cancelled, then confirmed. One declaration reached the server. With the relief fixture, opposing groups 617, 682 and 684 were also picked at all three distances. Arbitrary cluster sizes remain unverified. |
| Globe battle picking | Native 1280×720 left-click on a projected label opened Battle_Window as country 90 and Battle_Info_Window as country 66 in separate installed-world sessions. Observer counts used live units. Opening and closing sent no command. | Unit flags have priority. See `test_battle_map.py` and `test_battle_observer.py`. |
| Regional battle position | In `test_land_attack.py` the initial point remains fixed when a lower ID joins and the first attacker leaves. Reversing input rows produces the same point. Installed region 1090 retained the position through 44 rounds and settlement. All 33 tables matched across the combat and result reloads. | `production_relief.py` checks both the saved coordinates and disappearance of the marker. For [legacy encounters](../spec/native_client.md) without a valid point, reinforcement can still move the displayed estimate. |
| Third-country control | Installed day-zero region 1090, two arrivals on day 6. Country 90 won on day 45 after 44 rounds. Control went from 86 to 66 at minute 65,129. The server rejected annexation by 90. Six reload comparisons agreed through all 29 final tables. The native 1280×720 run checked the summary, Event_Log flag and camera, unchanged player, selection and command count. | `tests/production_relief.py` uses the observed starting armies and normal orders without foreign management. This encounter does not establish general combat balance. |
| Country unit lists | `tests/production_roster_rows.py` checks 194 country views, 9,362 rendered row identities, type labels, model names, quantities, values, positions, training, sale markers and presence of status and upkeep. All 193 foreign requests on the unmodified player view returned no private rows. | Separate render fixtures project each country as the owner. Draw callbacks exercise row values. Screen clipping, font metrics and foreign intelligence estimates are outside this check. |
| [Managed land advances](../spec/05_military_and_covert.md#managed-land-advances) | In 621 isolated border directions spanning 154 foreign countries, 466 scenarios routed an advance and 155 held. The planner selected 2,132 distinct objectives across the cases. A Greek advance against Albania matched all 33 tables on day 30 after four checkpoint comparisons. | Each border case stages a war and routes the first feasible advance through the server. Other assignments check scope and group uniqueness. The Greek case injects only the declaration. The current rule covers principal attackers. |
| [Managed crossings](free_play_readiness.md#managed-crossings) | Three British groups received crossing orders, one fleet stayed on station, and a second received an offshore order. The restored world matched 33 tables on day 23. The native Irish player observed both battles. | Staged declaration. Support requires a fleet already within range. |
| [Departing fleets](../spec/05_military_and_covert.md#managed-crossings) | All 48 synthetic forecasts matched actual movement. With two staged departures, three groups remained parked and the overland group still reached combat. All 33 tables matched on day 21. | `tests/production_land_objectives.py` and `tests/test_managed_crossings.py`. Only the country's own committed routes are projected. |
| [Distant fleet support](free_play_readiness.md#distant-fleet-support) | The Japanese controller moved one spare ship, then issued 14 crossings on a later review. All 34 tables matched on day 35. The native New Zealand session loaded mid-route and observed the landing with three land and two sea encounters. | Controlled war and withdrawal of initial peace consent. The fallback is an OpenPower policy. `test_passage_planner.py` checks both directed routes, stale plans, replacement coverage and peace. |
| Managed field defense | Cyprus mobilized groups 324 and 325 on day 4. Retaking regions 534 and 535 on days 9 and 11 cancelled each Turkish annexation separately. The player's day 6 offer led to peace on day 20. All 29 tables matched after reload. | [Defense rules](../spec/05_military_and_covert.md#managed-field-defense) use the campaign-free country schedule and require an explicit foreign management grant. The initial conflict was staged. |
| Defensive battle and military news | At 1280×720 Albania cancelled then confirmed an attack from the earth menu. Greece withdrew consent on losing Ipiros, counterattacked and recovered it after the player withdrew. With two naval battles underway, clicking the Ipiros marker selected arena 3. Retreat applied only to the player's units there. Battle summary, both Event_Log rows and btnGoto were exercised. In the installed replay group 493 received route 879 → 878 on day 22 and fought on day 28. All 31 tables matched across battle and withdrawal reloads. | `tests/production_field_defense.py` compares 0.6 seconds with six 0.1 second advances. A separate fixture checks refusal when a reinforcement is hostile to both sides. Regional news keeps 100 control changes. |
| Managed war over a year | The isolated installed world with Turkey and 193 foreign administrations ran 365 days with a 240-minute pending balance. Cyprus withdrew consent at minute 6,089 and bilateral peace settled at 29,129. All nine reload comparisons passed through 29 final tables and 2,351 fiscal reviews. The loop took 126.50 seconds and process peak working set was 193,794,048 bytes. | [Reproduction](free_play_readiness.md#managed-war-over-a-year). One conflict, one machine. Neither multi-front balance nor sustained client frame times follow from the headless run. |
| Historical managed war | Before field defense, Cyprus accepted a day 340 liberation proposal at minute 489,929 and peace followed at 494,249. Nine reload branches matched, including 29 tables on day 365. | The old occupation timeline is superseded by [military recapture](free_play_readiness.md#managed-war-over-a-year). |
| Managed peace | Native 1280×720, staged Cyprus declaration against player Turkey. War withdrew Turkey's initial consent. At minute 52,169 Cyprus offered peace. Reading the first Mail row sent no command. Only the player's Peace order closed the war. `tests/production_peace.py` also covers the opposite declaration, resistance during occupation and consent after liberation. All 28 final tables match across reloads and step sizes. | [Scheduled positions](../spec/05_military_and_covert.md#managed-peace-positions) require opt-in management. The offensive draw uses the module generator. The initiating foreign order is a fixture. |
| War participation | Native Albania → Spain via Aragon at 1280×720. Cancel sent no command. Declare War created one war, F3 and F4 preserved both opinions on pause, and Peace ended it. In an arranged third-party war, Albania joined each side in separate native runs. All four position controls were disabled. Tests cover third-party rejection, overlapping wars, local withdrawal and legacy consent. | [SDK evidence and limits](../spec/05_military_and_covert.md#war-participation-and-peace). Original activation timing and coalition recruitment remain unverified. |
| Nested map menus | Native 1280×720 right-click on Aragon (721) as Albania (2) offered Spain (161) for Relations and Quick Treaty. Government Approval changed the map. Alliance, partnership, military access and economic aid opened two-country drafts. Cancel and Relations sent no order. Apply retained Spain on A and Albania on B for access and aid. Alliance kept both countries on A with the no-war condition. Three server receipts confirmed creation before Spain declined all three on Resume. | A separate paused native run confirmed twelve non-war shortcuts. Ten invitations remained pending and the two embargoes became active. One peaceful pair tested. See [aid and restore](treasury_and_diplomacy.md#voluntary-economic-aid). |
| Debt relief | Native Quick Treaty in Aragon showed both directions. Spain declined Albania's request and accepted its offer. Opening and cancelling sent no order. The [production replay](treasury_and_diplomacy.md#foreign-debt-assumption-evidence) verified one settlement and 27 matching tables at day 16. | Multi-party payment, rejection, malformed input, zero strength and interest are fixture checks. The exact one-time classification and strings remain unverified. |
| Regional annexation | Native 1280×720 at Kyrenia covered Cancel, confirmation, speed five and Empire before and after transfer of regions 534 and 535. `tests/production_annexation.py` compares all 27 tables through day 185 with different step batching and a restore. Both group classifications match the age totals. A separate due claim checks capital relocation, reserves and orders. | [Type 18](../spec/04_politics_and_diplomacy.md#regional-annexation) protects the final territory. Unilateral submission and the reserve correction are interpretations. Only synthetic external saves exercise non-empty claim records. |
| Region liberation | Native 1280×720 Quick Treaty at Kyrenia with each player country. Turkey's offer returned regions 534 and 535 to Cyprus. Turkey rejected the reverse request. `tests/production_liberation.py` compares all 27 tables through day 16 after pending and resolved checkpoints. `tests/test_region_control.py` covers consent, active battles, capital recovery, order scaling and stale attacks. | [Type 19](../spec/04_politics_and_diplomacy.md#region-liberation) requires the exact proposed holdings. Liberation cancels any pending timers. Managed responses are opt-in. |
| Military withdrawal | A [staged visit](../spec/04_politics_and_diplomacy.md#military-withdrawal) exercised Quick Treaty and the native server. Cancel sent nothing. The signed offer waited for country 181's consent before its group 1294 returned from region 1854 to 2354. The headless replay matched 26 tables across pending and in-transit checkpoints. | Active country management was enabled in isolation. Tests cover blocked exits, withdrawal under revoked access, cancellation of inbound movement, readiness, merge, alliance, authority and relation thresholds. Original activation and allied weights remain inferred. |
| Military access | `tests/production_access.py` checks imported reciprocal access, a managed acceptance, no access while pending, actual movement and unchanged control, 25 equal tables on restore and withdrawal before entry. The native menu received an independent rejection. | [Stopping discrepancy](../spec/05_military_and_covert.md) needs an original-client replay. The positive case ran headlessly. |
| Land Attack | Native actor 2, group 7, region 1370. Cancel left the journal untouched. A second run confirmed Move. Direct Attack against group 419 during foreign inspection also reached combat. All ten Unit_Attack_Confirm_Window paths matched. | Land controller matches the target. No third-party intervention or naval attack. |
| Active combat continuation | `tests/production_movement.py` saved on day 7. All tables matched on day 30 after 137 steps versus 13.7 seconds in one call. On day 234 the restored game ended the encounter after 246 rounds. The attacker's infantry, ground, air and naval losses were 2,046 / 55 / 3 / 0. The defender's were 21,354 / 316 / 23 / 0. All eight counts matched the independent roster deltas by design category. Empty group 419 disappeared and military control passed to country 2. All tables survived the second restore. | One BYOD case with foreign management off. The result verifies state transitions and conservation. Combat balance and timing remain unverified. |
| Battle orders | At 1280×720 the player clicked the battle marker while inspecting the defender. Manual infantry defense, Full Assault from the six-item dropdown and Retreat were confirmed through dispatch, server receipts and snapshots. The live encounter ended after 20 rounds. The summary matched the server with MKD victorious (144 ground and 4 air losses) and ALB defeated (no losses). Closing it returned to the map and Pause worked. | One timed run. The round of input varies. The scene uses static unit labels and the tactical strip, with approximate climate choice. The two templates matched 25 and 39 GML paths. |
| Withdrawal and restore | The alternative day-seven branch in `tests/production_movement.py` applied withdrawal, saved, loaded and matched all tables after 30 × 0.1 seconds versus 3 seconds. Group 7 remained in region 1370, the defender retained control and a stale order failed. | Fixtures separately cover two arenas, coalition leadership, manual cancellation, missing designs and blocking reserve transfers while fighting. |
| Capital reach | `tests/production_movement.py` compares all 1,095 eligible day-zero capital routes to a reverse graph traversal. 1,092 routes succeeded, including 55 water crossings. Three paths required access that was unavailable. | Same permission policy, independent endpoint distance and graph traversal. The control check covers each entered region. |
| Named checkpoints | At 1280×720, Save created Київ 01 on speed 2. Cancelling replacement kept the original. Confirming wrote speed 4. F4 restored speed 4 and quick restored speed 1, both paused. | The F3 keyboard shortcut intentionally keeps quick save. |
| Restore | F3 quick save, return via F10, load from setup and in-game F4 replacement. A managed run restored country 2, minute 14,729 with 84 pending and 193 foreign controllers, paused. Both groups matched on each load. Old GPU resources and previous server released. | Physical HiDPI remains unverified. |
| Mail | The native client opened a receipt from lstMailItem and acknowledged Generic_Message_Window. A staged military access invitation on the installed map passed native View, Accept and Reject checks. Only the detail buttons sent commands. Both outcomes persisted through reload. Fixtures cover local dismissal and invitations on both sides. | Grouping repeated movement refusals and full message coverage remain open. |
| Player history | Initial sample and 730-day bounded history remain contiguous through restore. The ledger balance and the three population cohorts are checked on the production world. | Twelve supported indicators. No interpolation of missing data. |
| Foreign fiscal response | `tests/test_fiscal_response.py` exercises isolated losses, interest-only losses, projected tax receipts, political cost, custom policy constraints, and a restored queued tax increase. The acceptance changes annual revenue and approval while preserving cash. | The [decision rule](../spec/06_ai_and_events.md#foreign-income-tax-decisions) uses the last two settlements. Opt-in management only. |
| Ranked foreign budgets | `tests/test_budget_review.py` covers ranking, affordability, recovery, authority and atomic rollback. Across 1,826 days the 193 foreign controllers made 982 program reviews and applied 792 orders changing 6,045 fields. All ten player spending ratios stayed unchanged through 24 restore comparisons. | [Rules and scheduling](../spec/06_ai_and_events.md#ranked-free-play-budgets). At the end, 56 foreign countries had at least one unfunded basic service, compared with 66 in the control. See the [paired recovery runs](treasury_and_diplomacy.md#restoring-unfunded-services). |
| Budget observations | `tests/reference_budget_reviews.py` found changes in 211 of 1,351 country intervals. At least eight lines changed in 192 intervals. The initial ten-line plan matched all fields in 123 of those 211 changed intervals. | Eight local snapshots provide endpoints only. The decision cadence and recovery policy are local choices. |
| Foreign administrations after routing | The 365-day run with 193 foreign controllers recorded 2,345 reviews, 1,468 accepted actions, four elections and ten economic events. Day 365 estimates were 6,679,806 table bytes and 337,727 serialized controller bytes. | Eight checkpoint comparisons, including the day after each restore. No player adviser. |
| Earlier foreign administrations | `tests/managed_world.py` with 1,826 days recorded 11,140 reviews, 4,781 accepted decisions and 165 election records. At each sampled checkpoint compare all tables, controllers, grants, diagnostics and clock after advancing the restored and uninterrupted branches through another day. End estimates were 4,390,235 table bytes and 322,461 serialized controller bytes. | Process working set sampled at 23 progress records ranged from 168.5 to 198.1 MB. Peak working set was 202.3 MB. This is one process and duration. Opt-in fiscal review and bounded responses only. |
| Joint embargoes | The economic and weapon tests in `tests/production_embargo.py` each exercise acceptance, refusal, a partial-day restore and 28 matching tables at day 16. Native input from Politics through Add/Remove, Confirm and Mail shows an economic refusal and its reason. | Management must be enabled. The weapon handler uses the SDK side A comparison. Its native reply and exact reference behavior still need independent verification. |
| Treaty membership | `tests/test_treaty_withdrawal.py` covers public entry, waiting for consent, blocked invitations, decline, stored restrictions, suspended exit on both sides and restoration without automatic re-entry. The economic invitation smoke accepts an offer and withdraws through the original Modify slot, then compares all treaties after restore. | The native withdrawal is from active membership. Suspended withdrawal uses synthetic conditions and a real save round trip. |
| Foreign alliances | After the USA left treaty 1, the UK invited it on day 91. Save and restore matched all 29 tables and globals. Native Mail and Treaty Details covered acceptance, withdrawal and refusal. A separate public-entry sweep exercised 193 countries on both sides of the admission threshold. | [Reproduction and evidence](free_play_readiness.md#foreign-alliance-check). Public-entry observations were staged. The private invitation used the installed relationships. In a separate 1,826-day managed run, countries 142 and 181 formed alliance 152 without player intervention. The final restore retained reciprocal passage. Frequency and military rankings remain approximations. |
| [Treaty sponsorship](free_play_readiness.md#treaty-eligibility-and-pressure) | An observer scrolls the eligible list, sponsors a staged access offer and withdraws. Both round trips verify the treaty table after reload. All 195 list sizes from 0 to 194 preserve flags and IDs. | Tests cover third-party actions and displayed shares. Eligibility differences and AI responses require separate evidence. |
| [Treaty creation](free_play_readiness.md#treaty-text-and-membership) | Native creation through Treaty_Details_Window and Add_Remove_Window used a typed name, private membership, player 1 and pending invitee 2 on A. All 17 descriptions and both participant layouts were exercised at 100% and emulated 150%. Tests cover anarchy, locked alliance relations, two-sided consent, duplicate commands, embargoes and rejection. | The client projection of eligibility is advisory. The server rechecks on submission. |
| Border policy | Native Open/Closed selections for immigration and emigration, each applied and restored. Compare the complete countries table before and after every request. A mixed law and border batch also covers rollback when a field is missing. | The old registry key shares the Internal_Laws template. |
| Used market | `tests/production_delivery.py` exercises the production world with registered country 2 as seller and local player 1 as buyer. Reject a foreign player command and a blocked purchase, save an active embargo, lift it on both branches, buy four units from listing 39 and verify both treasuries, reserve, remaining quantity and all tables. | Seller commands are driven at the domain boundary. No claim of AI sale initiative or native purchase coverage. |
| Production | `tests/production_delivery.py` orders three infantry, checkpoints on day seven, compares split and uninterrupted updates and deploys the delivered unit from the original reserve to region 14. The two continuations agree on every table. | Native 1280×720 also verifies Hold, High and Cancel in the installed priority slot without duplicate charges. Naval placement remains unverified. |
| Foreign production | In `tests/production_procurement.py`, three days into each order the saved queue matched exactly. Delivery took 16 days from the US to Israel (30 tables) and 26 from Canada to the US (31 tables). The server rejected an order before Canadian approval. Native 1280×720 checks covered a new supplier, both treasuries, queue entry and delivery to reserve 1809. The allied route also verified cancellation. | The setup uses authorized server commands in an isolated profile. Multiple simultaneous producers and cancellation by an exporting producer retain synthetic coverage. No independent reference replay of delivery time. |
| Elections | New-world calendar import, preserved legacy records, ineligible parties, empty ballots, missing incumbents and subsequent terms have focused checks. A restored native session showed the winning Panamanian party while the player remained Albania. | Historical results without stored coordinates remain readable with Go to disabled. No government change or election override. |

For reproduction run the SP2 quality harness and the explicit BYOD
tests with the engine virtual environment. Set `POLARS_MAX_THREADS=4`
and `OPENPOWER_MANAGED_DAYS=365` for the latest managed test. Use
1,826 days for the earlier long-run duration. Run
`python -m pytest -qs tests/managed_world.py tests/production_movement.py tests/production_delivery.py tests/production_procurement.py tests/production_treaties.py tests/production_economy.py`
from the module repository. Start the native probe separately from the
engine directory with the engine root on PYTHONPATH. The managed
movement and restore path uses `OPENPOWER_SP2_FOREIGN_MANAGEMENT=1`
with `OPENPOWER_NATIVE_MULTI_MOVE=1` and
`OPENPOWER_NATIVE_MOVEMENT_ONLY=1`. Clear all three for the full
default run. See [native checks](../spec/native_client.md).

For nested map menus, set `OPENPOWER_NATIVE_MENUS_ONLY=1` alone to
exercise the same Government Approval item before and after replacing a
session. The probe must click it twice with distinct command IDs because
the input bridge remembers completed commands across sessions. Add
`OPENPOWER_NATIVE_MOVEMENT_ONLY=1` to start directly with Albania for
the shorter menu check. Set `OPENPOWER_PANEL_SCREENSHOTS` to a temporary
directory to capture THEMATIC, RESOURCE_MENU, RESOURCE_SELECTED,
PRODUCTION_CEREALS, PRODUCTION_MARKET_AD, QUICK_TREATY, QUICK_DRAFT
and RELATIONS.

### Responsiveness sample

After caching rounded event rates, the isolated speed-5 probe returned
all 129 receipts. Command-to-client p95 was 293.31 ms and the median day
step was 155.03 ms, close to the same-day baseline of 295.41 and 156.00 ms.
A separate paired replay measured the event calculation directly and
verified saved continuation. See [economic event preparation](free_play_readiness.md#economic-event-preparation).

After batching the simulation, the isolated 22-second speed-5 probe
returned all 129 receipts with 36 extra catch-up steps. The single
pause took 119.90 ms. The polling client did not draw frames. Catch-up
batches can include day boundaries. This probe uses default management
settings, while the [30-day replay](free_play_readiness.md#simulation-cost-and-continuation)
enables foreign administrations.

| Interval in ms | Samples | Median | p95 | Maximum |
| --- | ---: | ---: | ---: | ---: |
| Server day step | 36 | 164.37 | 364.42 | 367.86 |
| Other unpaused steps | 184 | 0.18 | 0.28 | 0.82 |
| Send to server receipt | 126 | 50.98 | 179.42 | 351.46 |
| Receipt to client snapshot | 126 | 34.52 | 210.79 | 364.45 |
| Send to client | 126 | 92.74 | 297.68 | 410.94 |
| Same, on a day boundary | 19 | 257.13 | 383.85 | 383.85 |
| Same, outside a day boundary | 107 | 85.40 | 230.69 | 410.94 |
| Same, in a catch-up batch | 41 | 132.03 | 365.54 | 410.94 |
| Snapshot encoding | 222 | 2.28 | 12.50 | 15.11 |
| Client polling interval | 1,280 | 17.03 | 18.19 | 26.47 |

#### Sustained sample after restore

The [day-365 movement replay](free_play_readiness.md#movement-order-writes-and-sustained-responsiveness)
compares 85 identical simulated days and all 36 tables. The IPC probe
also measures membership-review steps and client-visible latency for
commands overlapping those steps. The 65-second restored run after the
change observed all 378 receipts and reached that review.

In a later [paired route replay](free_play_readiness.md#land-route-preparation),
51 plans took 0.656 s, down from 0.833 s. The tables matched on each
of the 85 days. This comparison times the
headless simulation and the route solver.

#### Earlier routes and readiness sample

After adding routes and readiness, a separate 22-second run at speed 5
returned all 129 receipts. There were 126 repeated speed commands and
49 extra catch-up steps. Pause took 68.36 ms. This test polls IPC
without drawing. The day and catch-up categories may overlap.

| Interval in ms | Samples | Median | p95 | Maximum |
| --- | ---: | ---: | ---: | ---: |
| Server day step | 36 | 207.33 | 455.22 | 458.54 |
| Other unpaused steps | 183 | 0.14 | 0.29 | 0.39 |
| Send to server receipt | 126 | 68.80 | 214.63 | 425.58 |
| Receipt to client snapshot | 126 | 35.62 | 257.09 | 497.90 |
| Send to client | 126 | 107.02 | 328.57 | 516.72 |
| Same, on a day boundary | 20 | 308.95 | 516.72 | 516.72 |
| Same, outside a day boundary | 106 | 100.37 | 261.99 | 461.99 |
| Same, in a catch-up batch | 52 | 159.16 | 346.46 | 461.99 |
| Snapshot encoding | 221 | 2.22 | 10.60 | 11.83 |
| Client polling interval | 1,284 | 17.01 | 18.56 | 25.08 |

#### Earlier fiscal sample

The isolated 22-second speed-5 run after correcting fiscal settlement
returned all 129 receipts. There were 126 repeated speed commands and
49 extra catch-up steps. The single pause took 84.66 ms. The client
polls IPC without drawing frames. Day and catch-up samples can overlap.

| Interval in ms | Samples | Median | p95 | Maximum |
| --- | ---: | ---: | ---: | ---: |
| Server day step | 36 | 208.82 | 452.45 | 474.38 |
| Other unpaused steps | 183 | 0.16 | 0.30 | 0.78 |
| Send to server receipt | 126 | 59.80 | 215.13 | 385.56 |
| Receipt to client snapshot | 126 | 35.97 | 260.41 | 517.84 |
| Send to client | 126 | 103.29 | 335.68 | 535.85 |
| Same, on a day boundary | 21 | 296.67 | 505.77 | 535.85 |
| Same, in a catch-up batch | 53 | 145.12 | 335.68 | 439.06 |
| Snapshot encoding | 221 | 2.25 | 10.76 | 12.03 |
| Client polling interval | 1,278 | 17.02 | 21.71 | 25.20 |

#### Earlier projection comparison

Run `python ../OpenPower-SP2/tests/free_play_latency.py` from OpenPower
with the engine root on PYTHONPATH and POLARS_MAX_THREADS=4. Use a quiet
machine. The probe starts an isolated server and temporary profile. A
client polls at about 60 Hz without drawing. Speed 5 runs for 22 seconds.
These two runs predate the treaty import and posting changes.
Both runs returned all 129 executed receipts. The distributions below
cover 126 repeated speed requests and 36 committing steps per run.

| Interval in ms | Before median / p95 | After median / p95 |
| --- | --- | --- |
| Server day step | 215.49 / 462.23 | 175.72 / 387.31 |
| Other unpaused steps | 0.11 / 0.29 | 0.18 / 0.27 |
| Send to server receipt | 57.47 / 212.21 | 54.22 / 173.37 |
| Receipt to client snapshot | 36.47 / 265.11 | 34.82 / 226.49 |
| Send to visible receipt | 101.90 / 348.62 | 101.82 / 308.62 |
| Same, command on a day boundary | 317.90 / 552.15 | 263.74 / 316.11 |
| Same, command in a catch-up batch | 155.37 / 359.74 | 141.75 / 397.88 |
| Snapshot encoding | 2.23 / 10.82 | 2.22 / 10.80 |
| Client polling interval | 17.02 / 21.46 | 17.02 / 19.70 |

The catch-up samples differ in size (55 and 39). The number of extra
steps fell from 51 to 37. Single pause observations were 21.57 and
51.56 ms. These short runs do not establish a latency guarantee. The
fixed step and system order are unchanged. A local comparison after
starting AMDS as country 1 at speed 5 matched all values at days 1, 2,
16 and 22 (19, 19, 20 and 20 tables). The two empty illegal-identity
lists now retain List(Int64) instead of degrading to List(Null).

## Historical Free Play baseline, 2026-12-19

The sandbox starts on pause and has no scripted victory conditions. The
server dispatches commands and appends receipts before advancing an
unpaused module. Synthetic coverage includes all five speeds, an invalid
or missing player grant, a controller identity, duplicate IDs, stale
sequences, non-boolean pause payloads and invalid speed levels. Legacy
checkpoints are accepted without a mode. Incompatible modes, registered
controllers and invalid partial-day counters fail to load.

In an isolated production replay with four Polars threads, player country 1
started at minute 329. Save after seven 100 ms steps at speed 4, restore
on pause, resume and advance each branch another 42 steps. Both ended at
minute 3,209 with 60 pending minutes. All 18 tables were equal. Measured
wall times for the two committing callbacks in each branch spanned
229–451 ms. Non-committing steps took about 0.003 ms at the median.
This measures module advancement alone, excluding transport and rendering.
The synthetic replay also compares a single 24-second call with 240 steps.

Engine check-fast passed 44 tests. GPU-enabled verify passed 2,647 with
13 skipped and two deselected. All 13 import contracts held, basedpyright
reported zero errors and 5,690 warnings, and the full Repowise comparison
returned a warning. The security gate passed. Explicit GPU checks passed
24 tests with 54 subtests and the optional 4K benchmark skipped.

Before the central bar adjustment, full native runs completed 128 actions
at 100%, 132 at emulated 125% and 128 at emulated 150%. After replacing
the initial country with country 2, each selected speed 4 while paused,
resumed, crossed a day boundary, switched to speed 1, paused and saved.
Reload restored minute 3,209 plus 81, 69 and 84 pending minutes respectively.
The real-time pause point varies across runs. Compare each reload to its
own saved snapshot. The 1,826-day extended and full world tests passed.
Graphical and endurance workloads overlapped, so flip timings from these
runs are unsuitable for benchmarking.

The isolated pilot suite also passed with 0, 1 and 10 controllers. These
fixtures do not enable controllers in Free Play. The central bar change
passed 16 focused SP2 tests, 48 fast tests and 343 verification tests.
The GML audit matched 3,014 paths in 92 templates.

After trimming the central dock from 689 to 513 logical pixels, a native
probe opened and closed POL, MIL and ECO at 1280×720, 1600×900 (125%)
and 1684×1031 (150%) without selecting a region. The measured left edges
for both buttons and meters were 24, 84 and 144 logical pixels in all
three views. The launcher was at bottom left throughout. At 150%, the
button row started at y=592 and the meter row at y=650. The engine test
checks actual window width, reserved width, flag offset and template reuse.
Removing the unused top band reduced height from 96 to 75 logical pixels.
The flag, three launcher buttons and their meters retained identical input
rectangles at all three scales. The desktop probe opened and closed each
panel again without selecting a map region.

## Phase 4.1 strategic UI verification, 2026-12-19

See [native bindings](../spec/native_client.md) and the [36-panel inventory](../ui_port_inventory.md).
This section supersedes earlier startup and budget status below.

### GNU Unifont

The last DroidSans 150% process printed `NATIVE PASS` after replacement
but exited nonzero during a pyglet Win32 COM callback. Its log ends at
`com.py:286`. It is excluded from the completed runs. No retry or exit
code override was added. The two smaller DroidSans runs passed.

The first 150% Unifont run completed 116 actions, restore and replacement
with a clean exit. Its 36-panel audit counted 398 observations, 52 disabled.
Long names displaced status columns in both party tables. Move the variable
length name to the last column, retaining the entire name and stable row ID.
The tested TrueType file reports eight-pixel advances for i, W, Ї, є and Я
and sixteen for 中 at a 16-pixel reference size. This measures font metrics
only. The native renderer uses 14 logical pixels and merged icons.

Final Unifont runs with the reordered party columns all exited cleanly.

| Framebuffer | Scale | Actions | Apply route | Median / p95 flip interval (ms) |
| --- | --- | --- | --- | --- |
| 1280×720 | 100% | 116 | Direct | 16.817 / 26.163 |
| 1600×900 | 125% emulated | 120 | Dirty close | 16.795 / 27.249 |
| 1684×1031 | 150% emulated | 116 | Direct | 16.800 / 28.645 |

Each produced 58 panel captures and 398 named observations across 36
panels, 52 disabled. Each selected 1053, verified the 4,500 refund on a
5,000 order, restored 05:29 paused and replaced player country 1 with 2.
The final SP2 checks passed 75 focused, 48 fast and 328 verification tests.
The 92-template audit matched 3,014 paths.

In an isolated ImGui/FreeType 2.13.3 test, oversampling 1×1, 2×1, 2×2 and
3×3 produced identical glyph alpha bytes per scale for AaWЇєЯ. Light and
disabled hinting softened edges but increased the sampled advance at 125%
from 6 to 7 logical pixels. At 150% it stayed at 7. Both remain experiments.

### Isolated native input and country inspection

At emulated 150%, 240 alternating shortcut and launcher actions completed
without injected interference. The bridge sends a press and a release in
different frames. Injecting a Ctrl event alongside B turned the shortcut
into Ctrl+B. Mouse motion between ECO press and release changed the pointer
from (155, 65) to (561, 343). With identical interference both repetitions
of both actions failed in interactive mode and all four succeeded with
isolated ImGui input. These coordinates are trace observations only.
No dispatch was retried. The earlier sporadic failures lack equivalent
frame traces. Physical HiDPI remains untested.

Two isolated 150% runs before the new navigation checks passed with 104
and 108 actions (direct Apply and dirty close). The expanded smoke follows
the map context to the political owner while retaining the player, opens
constitutional form through the laws overview and checks four border
changes against receipts and the entire countries table. A separate attempt
stopped when the picker scrolled to Iran and hid Home. The probe now scrolls
back using the picker bounds before requesting Home.

The expanded DroidSans runs sampled 120 steady flip intervals after 30 warmup frames.
Median and p95 in milliseconds were 16.823 / 25.977 at 1280×720,
16.856 / 26.553 at 1600×900 (125%) and 16.778 / 30.531 at 1684×1031
(150%). The higher 150% tail warrants repeated paired measurements.
These samples exclude conversion, world creation and panel capture.

Engine check-fast passed 44 tests. GPU-enabled verification passed 2,639
with 13 skipped and two deselected. All 13 import contracts held and
basedpyright reported zero errors and 5,690 warnings. The explicit GPU suite
passed 24 tests and 54 subtests, with the optional 4K benchmark skipped.
SP2 passed 74 focused tests, 48 fast checks and 327 verification tests.
The GML audit matched 3,014 paths in 92 templates. These checks do not
establish historical indicator provenance or government transition effects.

### Earlier paused input follow-up

The three unmodified baseline runs that completed used 1280×720 at 100%,
1600×900 at emulated 125% and 1684×1031 at emulated 150%. Each control
audit found 36 panels, 398 named observations and 52 disabled. The first
150% attempt stopped at the Budget shortcut and is retained separately.
Independent baseline flip intervals (median/p95 in ms, 120 samples) were
16.795/28.922, 16.906/26.597 and 16.723/25.980 respectively.

The instrumented production experiment recorded the ImGui resize column,
row return value, live cell geometry and mouse position. At 125% both a
semantic midpoint click and a stationary Arcade press selected resize
column 4 instead of the order. After restricting resizing to the header,
both centers, all five cell centers and the first body separator selected
the order once at each scale. The corresponding header activated resize
column 0. A point outside the row selected nothing. Map selection held,
the build and cancel receipts executed and the queue, refund and population
checks passed. The engine regression also drags the header and measures
column growth. These observations do not establish native monitor scaling.

For the POL traces in the inventory, set `OPENPOWER_POLICY_DIRTY_APPLY=1`
to apply through the dirty-close confirmation, re-open each panel from POL
and test Discard. Unset it for direct Apply followed by Discard. Rejection,
retry, legacy data loss and invalid principals use fixtures.

Completed native runs after the modal fix (30 warmup frames and 120
measured intervals, no concurrent test suite) gave the following results.

| Ratio | Apply path | Actions | Median / p95 ms |
| --- | --- | ---: | ---: |
| 100% | Direct | 104 | 16.972 / 26.083 |
| 125% emulated | Close and reopen both panels | 108 | 16.722 / 30.565 |
| 150% emulated | Direct | 104 | 16.890 / 27.221 |

All three completed Discard, selected territory 1053, cancelled the order
after a semantic midpoint click, restored at 05:29 paused and replaced
country 1 with 2. Each control audit covered 36 panels, 398 named controls
and 52 disabled controls. Each run captured 54 panel states. Only the last
150% run includes the extra policy readiness waits. Separate failed runs
are recorded in the debt register. The 125% tail increased relative to the
baseline. Single samples cannot establish a performance trend.

After the changes, engine check-fast passed 44 architecture tests.
GPU-enabled verify passed 2,637 with 13 skipped and two deselected.
All 13 import contracts held, basedpyright reported zero errors and 5,690
warnings, and the full large-change review returned a warning. The security
gate passed. The separate GPU suite passed 24 tests and 54 subtests with
the opt-in 4K benchmark skipped. SP2 check-fast passed 48, verify passed
305, and the local GML comparison matched 92 templates and 3,014 paths.
The following table records the earlier handoff baseline.

| Capability | Test and observation | Limit |
| --- | --- | --- |
| Layout structure | tests/audit_ui_layouts.py compared 92 compiled templates and 3,014 component paths to local dialogs.gml, including type, explicit width and height and child offsets | Excludes root placement, runtime code, assets and visual parity |
| Active UI | tests/native_client_smoke.py checked registry IDs with AST and opened and closed all 36 windows using the native manager. The semantic input bridge exercised country 2 preview and return to 1, More Info, POL to laws and both migration status controls, MIL to unit list, DEM to migration, ECO to budget and B twice. | No Base or GameLayout import. The manager sweep does not prove all click paths. |
| Military | All 1,022 day-zero GSS design types match DATABASE.GDB DESIGN.TYPE_ID by DESIGN_ID. Unit 1 listed then unlisted via two SP2MilitaryAction receipts and verified in authoritative sp2_selling_units. | Legacy unit_type remains separate from unit_type_id. |
| Dialog navigation | Native clicks on treaty participants, guide next/back/close, party roster, history trend, event controls, receipt details, target selection and economic overview | Selected branches only. See per-window blockers in the inventory. |
| Party data | Local day-zero lookup resolved 2,143 of 2,143 party name references. Afghanistan regime 9 displays two parties with 85% and 15% support, excluding four alternative regimes. | Labels absent in old saves fall back to IDs |
| Commerce | Native stock shared infantry order and cancellation, two server receipts, queue, treasury and population checked. The base quote was 5,000 and the refund 4,500. | Used purchase tested with fixtures only |
| Design metadata | DESIGN_ID join verified all 12 levels and the type for 1,022 day-zero designs. Local SDK 1.5.7 CalculateUnitCost agreed for all 1,022 and 5,000 synthetic vectors. Tests retain 20 synthetic reference quotes. With research unlocked for valuation, custom creation reproduced prices, types and characteristics for all 1,022 installed models. | The SDK comparison is a local audit, not a CI dependency |
| Country data | Day-zero lookup covers all 245 languages, 77 religions and 193 climate string IDs across 194 countries. The laws table includes nine saved flags. | Other locales and old checkpoints require separate testing |
| Constitutional form | The GSS zero date maps to 2001-01-01, all 163 nonzero saved elections decode to calendar dates. Native country 1 shows Kabul and 2004-08-01. Tested martial law and controlled capital selection, repeated toggles and the combined stability effect. | Capital relocation and rejection on close tested with synthetic states. Regime change unavailable. |
| Laws | Native Apply changed suffrage and made a language official. Fixtures cover legal, illegal and official status, last-group protection, rollback and ownership. | No full government or anarchy transition model |
| [Technology trade](free_play_readiness.md#technology-trade-and-continuation) | All 1,797,216 country-pair and track ranges matched. Native acceptance, reload and a new offer passed at three scales. All 29 tables matched after three days. 19 designs unlocked on acceptance and persisted. Mixed payment failure rolls back all assets. | Prices use target-level estimates. Autonomous initiation is unverified. |
| [Foreign trade response queue](free_play_readiness.md#foreign-trade-response-queue) | 193 responses over seven days. All 30 tables matched at day eight after restoring the first review. Inactive, unmanaged and revoked recipients leave the 32 daily slots available. | Controlled player proposals, with foreign management explicitly enabled. |
| [Regional trade](free_play_readiness.md#regional-trade-and-continuation) | All 2,604 prices match ordered SDK arithmetic. Native exchange, reload and a new proposal at three scales. Three days of replay match all 29 tables. 41 single-region swaps retain 82 valid capitals. | AI uses an approximate benefit comparison. Autonomous buyback initiation is outstanding. |
| [Incoming cash trade](free_play_readiness.md#incoming-cash-proposals) | Two offers from one country, private Mail, exact amounts in Trade_Detailed_Window, explicit acceptance or rejection and full country and offer table comparison after reload. | Controlled proposals on the installed world. This does not establish autonomous initiation. |
| Trade and resources | Native resource modifier and [two-sided cash offer](free_play_readiness.md#bilateral-cash-entry-and-review) to country 2. Exact whole-dollar values, withdrawal and subsequent inspection passed. Test fixtures cover acceptance, withdrawal, expiry, recipient rights, policy consistency and balance validation. The legacy tax path cannot tax a publicly managed sector. | This probe does not settle an offer or cover non-cash assets. |
| Diplomacy | Participant modal exercised natively. Both sides, mail side A, refusal and sponsorship tested in fixtures. | No autonomous diplomacy |
| Funding and orders | Native workflow exercised research tabs, applied ground funding, sent a defense research start, disbanded unit 1 and ordered reserve 17 to the capital. Cell creation and training crossed the server boundary. | No campaign time advanced. Completion of future operations is a separate test. |
| Rates | Native Economic Health rate step applied 0.001 to the fraction. Tax and interest Apply together in a fixture. | Full SDK historical markers, wage and debt financing remain open. |
| Authority | Server accepted tax 0.135297333 to 0.5 and both infrastructure and education to 0.5 with one allocation order. Foreign principal and invalid order rejection covered in synthetic tests. | No autonomous execution |
| Rendering and state | Real Arcade and ImGui, GPU political texture readback for 2,604 territories and 194 owners before and after restore. Pan, zoom, click and highlight selected 1053. | Frame timings below exclude startup and conversion. |
| Session isolation | Quick save via system strip, later save via Budget, return to setup, reload, compare values, start country 2, verify reset selection and closed ECO, release render resources and server | Campaign paused at 2001-01-01 05:29 |
| Regression | quality.ps1 check-fast passed 48, verify passed 294. Engine verify with GPU enabled passed 2,634 with 13 skips and two deselections. | Existing warning debt recorded separately |

The server contract pass at 1280x720 recorded 98 bridge actions and 52 local
captures (36 registered windows and 16 secondary states). The probe loaded
only sp2, saved, restored and then switched principal country. It asserted
the restored tax, interest, spending ratios, martial law, suffrage, language
status, funding, pending cash offer, cell count, deployment group, disband
and defense program. The clock stayed at 2001-01-01 05:29. Frame intervals
were 16.772 ms median and 25.734 ms p95 for 120 samples after 30 warmup
frames. The receipt categorization and side-A mail correction were exercised
separately in test_service_panels.py. Both engine and SP2 emitted 116 pyglet
deprecation warnings. Engine basedpyright reported 0 errors and 5,690 warnings,
13 Import Linter contracts held and 44 architecture checks passed.

An earlier SDK data follow-up at 1280x720 observed median 16.894 ms and p95 26.454 ms
during concurrent verification. Treat this as a smoke measurement only.
The follow-up with the same logical viewport, a 1600x900 GL framebuffer
and 1.25 emulated monitor ratio completed 98 actions, 52 local captures,
save, restore and country replacement. Flip intervals measured 16.837 ms
median and 27.346 ms p95 during concurrent verification. Both runs picked
territory 1053. Both read back 2,604 GPU territory entries and 194 owners
before and after reload. That earlier probe used the design label. The
follow-up above supersedes its input workaround.

A local production-data audit found 194 complete law records, 194 research
records and 3,347 cities. Of 194 countries, 127 had more than one eligible
capital. The 163 nonzero election timestamps include country 158 in anarchy,
so the form displays 162 dates. See Repowise cbe0bf0e. A read-only sweep of
ground funding at 0, 0.5 and 1 for each country verified all 582 allocations
preserve the branch total, research levels and locked nuclear data. This
exercise of the projection is separate from the native Apply scenario.

The current first-frame control sweep reports 398 semantic observations,
including 52 disabled in that state. This includes conditional actions such as
Apply before a draft exists. The numbers do not measure workflow completion.
The focused GPU invocation passed 24 tests with 54 subtests. The separate
4K benchmark depends on deferred Base assets and was not enabled.

Earlier native swap intervals in milliseconds. Thirty warmup frames followed by 120 samples with
the strategic HUD visible and Budget hidden. Monitor emulation changes only the
logical dimensions and ratio, using the physical GL framebuffer for rendering.
The CPU and GPU were shared with other checks. These are observations, not an FPS guarantee.

| Logical | Framebuffer | Scale | Median | p95 |
| --- | --- | --- | --- | --- |
| 1280x720 | 1280x720 | 1.0 native | 16.800 | 27.776 |
| 1280x720 | 1600x900 | 1.25 emulated | 16.805 | 25.882 |
| 1123x687 | 1684x1031 | 1.5 emulated | 16.732 | 24.915 |

The 100% and 125% traces precede the compact-window close fix. The
150% retry explicitly returns from the overview before requesting panel
close. The independent host-close branch is covered by a regression test in
test_economy_windows.py. The camera focus helper and strategic label offsets
were refined after the first two captures.

Flip intervals exclude panel capture, opening previews, world startup and BYOD
conversion. Compared with the earlier 16.773 / 20.358 ms at 1280x720, the
median was similar and p95 increased. An earlier 1280x720 run without concurrent quality jobs measured 16.800 ms
median and 24.356 ms p95. The p95 increase persisted. A paired comparison
against the earlier client on this machine is still needed to attribute it.

## SP2-first native milestone, 2026-12-17

[Native contract](../spec/native_client.md)

| Capability | Evidence | Scope |
| --- | --- | --- |
| Native launch and read-only Budget | tests/native_client_smoke.py | Real Arcade, production BYOD, 194 countries and 2,604 territories |
| Tax apply and checkpoint | Same native probe | Server executed 13.5297333% to 76%, fresh server restored 76% |
| Rejection, discard and resume | tests/test_interactive_client.py | Synthetic state, real IPC, mocked widgets, foreign country, AI identity and invalid rate denied |
| Headless isolation | tests/test_session_boundary.py | No graphical dependency required |

**Latest validation** [Treasury and relationship investigation](../treasury_and_diplomacy.md) supersedes the frozen-pair results. BYOD target convergence is active. NobleCause member pairs now gain twice per shared treaty per the SDK loop (sp2_data_access_layer.cpp L3283-3310); day-344 bilateral MAE 1.369 (was 1.476), material direction agreement 97.29% (was 96.89%). Approval MAE .06301, treasury excess 1.116 trillion. 100 collected regressions passed. Autonomous diplomacy remains disabled.

**Sequential verification** [Extended campaign evidence](../extended_reference.md) supersedes earlier missing-capture and initial budget clock assumptions. Native checkpoint prefix validated on eight v7 pairs. Independent day 344.25 holdout cash error +1.116 trillion. Autonomous diplomacy remains gated. 94 regressions passed.

# OpenPower-SP2 Capability Verification Matrix

See [Spec 01 (scheduling)](../spec/01_scheduling_and_time.md), [Spec 03 (funding basis)](../spec/03_economy_and_budget.md#discretionary-program-funding-basis), and [Port Parity Audit](../port_parity_audit.md) for current contracts and parity status. Default autonomous execution remains off.

| Area | Current evidence | Boundary |
| --- | --- | --- |
| Clock | Hourly virtual observations, deterministic frame splits and checkpointed partial days | 170 turns against 153 recorded. Raw engine frames are diagnostic inputs |
| Resource demand | All 194 independent totals agree on both captures. Recalculation applies the government factor once | Prior raw-volume comparisons predate conversion |
| Annual budget | Effective demand, funding ratios, fixed costs and debt checked | Research display supported. Other nine bases inferred. Annual shortfall 1.391 trillion |
| Global cycle | First market, IMF and cash settlement at hour 388 verified across checkpoint | [Current receipts and estimated program costs](../spec/03_economy_and_budget.md#imf-pool-and-the-budget-window) determine eligibility. |
| Domestic actions | Budget, taxes, resources, laws, parties | Selected writes and rejection isolation. No general guarantee of policy effectiveness |
| Controllers | Explicit grants, persistent queue and cooldowns, 730 days with 1 or 10 countries | Approval below controls. No autonomous diplomacy |

## Earlier verification records

The consolidated historical audit summary below preserves verified boundaries from early stabilization passes (superseded point-in-time reports were retired after verifying their unique findings into [Spec 01](../spec/01_scheduling_and_time.md), [Spec 03](../spec/03_economy_and_budget.md), [technical_debt.md](../technical_debt.md), and [port_parity_audit.md](../port_parity_audit.md)).

| Path | Inspected or corrected | Evidence and limits |
| --- | --- | --- |
| Core, scheduler, controller, budget | Cursor validation before restore, host grants, queue, pre-market dispatch, treasury aliases | 13 registered systems, corrupt-step rejection, host reload, domestic policy matrix. Exact fiscal parity remains open. |
| Domestic | 10 ratios, 2 tax fields, 6 flags, 54 resource fields and party status | Synthetic writes and wrong-actor rejection. Party leadership protected. Policy storage does not imply a revenue model. |
| Diplomacy | Create, join, leave, suspend, terminate, and opt-in bounded diplomatic AI | All five commands have negative authority probes. Consent policy, 6-category treaty conditions (`modules/sp2/treaty_conditions.py`), dynamic `military_rank` recomputation (`SP2RankingsSystem`), deterministic suspension/reactivation (Side A & voluntary Side B), administrator succession, rollback fault injection, and differential comparison input guards (`require_diplomatic_comparison_inputs`) are implemented and tested (tests/test_sp2_diplomacy.py, tests/test_sp2_diplomatic_pilot.py). Opt-in bounded diplomatic AI (`modules/sp2/diplomatic_pilot.py`) supports peaceful cooperation, independent incoming-proposal evaluation, de-escalation, fiscal/political safeguards, anti-churn cooldowns, and fiscal-controller coexistence via `SP2DiplomaticAction` only. Discrete events integrated (IterateLossRelationsFromPressure, government-change deltas, RelationsNotAtWar restriction; see Spec 04). Controller saturation attributed via structured no-action diagnostics (`sp2_diplomatic_review_diagnostics`): inactivity decomposes into budget exhaustion, candidate exhaustion (historical pair memory, inertia floor, conditions), and safeguards; the permanent lifetime-budget defect is corrected by refreshing the budget after one idle cooldown window, with controlled tests for equilibrium adaptation and pending-invitation lifecycle. Autonomous diplomacy remains disabled by default. |
| Abstract military | Declaration, peace, move, cancel, retreat, disband, bombard, design, two research starts, production, cancellation, training, listing, purchase, assignment and launch | All 17 have negative authority probes. Added group ownership, nullable ID protection and treasury handling. Legacy fixtures reference detached IDs. Referential integrity for absent entities and full payment rollback fault injection remain open. |
| Covert | Create, disband, dormant, activate, train, deploy, prepare, cancel and execute | Tests cover foreign cells, wrong actors, target changes, invalid parameters, duplicate charges, cancellation, missing pairs and checkpoint continuation. |
| Importers and data | Buffer bounds, comparison keys, output hashes, source-specific staging, market adapter | Damaged cache regeneration tested. Resource order checked against SDK 1.5.7 common resource enum. Gross production and demand populate the model's desired columns. This mapping remains an economic approximation. |
| Runtime and quality | Reviewed system order, shared balance helpers, persistence and static diagnostics | Ruff clean. No comprehensive type or performance audit of all helper branches. Historical risk unavailable on the uncommitted checkout. |

## Historical capability inventory

The original evidence labels below refer to earlier fixture runs. Use the current results above for changed paths.

| Capability | Implemented | Tested | SDK reference | Comparison | Evidence and limits |
| --- | --- | --- | --- | --- | --- |
| BYOD Discovery & Inventory (`ModInfo.xml`, SHA-256) | Yes | Yes | Yes | Yes | Verified on Steam SP2 v1.5.7 |
| Country and region save decoding | Yes | Yes | Partial | Structural | 194 countries, 2605 region records including the unowned entry |
| Localization (`.gst`, 18,657 strings) | Yes | Yes | Yes | Yes | UTF-16LE exact decode |
| Geography (`region.graph`, 6,160 nodes / 311,358 loose edges) | Yes | Yes | Partial | Partial | Edge `flags`/`weight` semantics unresolved |
| Clock & Scheduling (`SP2ClockSystem`, `SP2SchedulerSystem`) | Yes | Yes | Yes | Partial | Verified `0.0705d` round-robin + `internal_counter == 1` global-cycle wrap; 5-stage order verified |
| Country Rankings (`SP2RankingsSystem`) | Yes | Yes | Yes | Pending `day30` | `EconomicScore = gdp * econ_health`; `PoliticScore = ((stab+appr)/2)*(1-corr)*gvt_type` |
| Country Economy: Infra & Telecom (`SP2CountryEconomySystem`) | Yes | Yes | Yes | **Verified (`day0->day15`)** | `Iterate_Infrastructure_Expected` & `Iterate_Telecom_Expected` (`L760-793`): 0.00% delta err, max `3e-8` (float32 ULP) across 2,605 territories |
| Country Economy: Demand (`SP2CountryEconomySystem`) | Yes | Yes | Yes | **Verified (`day0->day15`)** | 5,238 country-resource rows via SDK `GCountryData::IterateDemand` (`L241-293`) + corrected `military_owner_id`: **`0.0309%`** rel sum err, mean `$806.03`, median **`$54.24`**, max `$127,345` |
| Country Economy: Production & Partnerships (`SP2CountryEconomySystem`, `sp2_treaty_bonuses.py`) | Yes | Yes | Yes | **Verified (`day0->day15`)** | Runtime `.gss` v7 treaty decoder (`114` treaties, `40` active EP) + SDK `UpdateEconomicPartnershipBonus` (`L2059-2105`): pre-crash `cid 5..138` (134 countries) at **`0.009%`** rel sum err & **`$0.00`** median abs err; controlled-event replay (`stock_market_crash` @ `cid=139`) brings all 5,238 rows to **`0.712%`** rel sum err & **`$0.00`** median abs err |
| Economic Random Events & Controlled Replay (`sp2_random_events.py`) | Yes | Yes | Yes | **Effect-verified (`day0->day15`)** | Separated event definitions (`StockMarketCrash`, `EconomicDepression`, `EconomicBoom`), injectable checkpointable RNG (`SeededRandomSource`), and reference-testing-only controlled replay (`cid 139..157`: `0.125%` rel sum err, `$0.03` med); native SP2 `m_QuickRandom` stream not yet replicated |
| Regional Demographics (`SP2DemographicsSystem`) | Yes | Yes | Yes | **Verified (`day0->day15`)** | Cohort mortality (`5x`/`1.5x`), aging (`1/15`, `1/50`), `emigration_closed`/`immigration_closed`, `ReturnInteger64` floor: `0.09%`/`0.02%`/`0.02%` rel sum err, median `0`, max `2` people across 2,605 territories |
| 27-Resource Two-Stage Market (`SP2MarketSystem`) | Yes | Yes | Yes | Pending `day30` | EconomicRank-ordered greedy matching (`ExecuteMarket` L3198-3285); awaiting `usa_day30.gss` |
| IMF Redistribution (`SP2IMFSystem`) | Yes | Yes | Yes | Eight snapshots | 50% need and 50% relations (`IterateIMF` L3287–3362). Conservation and checkpoint checks passed. |
| Global Migration (`SP2MigrationSystem`) | Yes | Yes | Yes | Pending `day30` | `PoliticRank`-ordered greedy host fill -> `immigration_level` (`L2044-2102`) |
| Country Budget, Ratio Spending & Debt (`SP2BudgetSystem`) | Yes | Yes | Partial | Pending `day30` | 365.0-day year & global-cycle trigger verified; awaiting `usa_day30.gss` |
| Behavioral Comparison Toolkit (`comparison.py`) | Yes | Yes | N/A | N/A | Field-level tolerances, earliest-divergence & JSON report |
| Economic & Territory Inspection Adapter (`inspection.py`) | Yes | Yes | N/A | N/A | Authoritative read-only view models |
| Domestic Politics & Elections (`SP2PoliticsSystem`, `sp2_political_factors.py`) | Yes | Yes | Yes | **Accepted (`day0->day15`)** | 2,143 parties decoded (`193/194` leaders), scheduled 4-yr `IterateForElections` live in `SP2PoliticsSystem`: **`gvt_approval_expected` `0.11%`** (med `2.6e-5`), **`gvt_approval` med `1e-6`** (6 countries differ from AI/stochastic events), **`gvt_stability_expected` `0.00%`**, **`gvt_stability` `0.05%`**, **`corruption_level` `0.35%`** (med `0`), **`human_development` `0.48%`** (med `0`), **`pop_in_poverty` `2.49%`** (med `0`) |
| Diplomacy, Relations & Treaties (`SP2DiplomacySystem`, `treaty_save_decoder.py`) | Yes | Yes | Yes | **Accepted (`day0->day15`, NobleCause corrected)** | Full SDK `CalculateExpectedRelations` (DB `RELATIONS.tsv`, `GVT_TYPE_RELATIONS`, 9 laws, illegal religions/languages, emigration borders, `CulturalExchanges`, `NobleCause`) across 18,721 pairs: **`med_abs = 0.0075`**, **`92.1%` (`17,238/18,721`) within `0.05`**, **`93.9%` same direction**; NobleCause member pairs gain +2 per shared treaty (SDK scans each member; corrected after day-344 audit, MAE 1.476→1.369); `7.0d` relation history (`7.0 -> 21.0`); `UpdateHumanDevelopmentBonus` (`191/194` `< 1e-6`); automatic `ExecuteSuspension` & Mod API `state.current_actions` dispatch verified |
| Military Movement, Combat Model & Bombardment (`SP2MilitarySystem`, `sp2_combat_tables.py`, `sp2_combat.py`, `sp2_bombardment.py`) | Yes | Yes | Yes (except `common_lib` `HitCheck`/`Damage`) | **BYOD land encounter and synthetic checks. Independent war save pending.** | BYOD imports `unit_types.xml` (20), `types_characteristics.xml` (200), and `efficiency.dat` from `sp2.glm` (400); SDK `GArena` 1D positioning (`0..100`, `CoveredDistance`, 30m minimum movement interval), `TargetScore`, D20 stealth check, missile payload/rearming (`MissileRearmingDelay`), `ComputeCombatSide` coalition reinforcement, naval/land separation, `OnUnitsHit` HP->Qty ceiling division, naval offshore bombardment (`PerformOffShoreBombardment` military + 1% infra/resource damage), and post-combat valuation/upkeep sync |
| Military Production, Research, Unit Design & Marketplace (`sp2_research_and_design.py`, `sp2_production_and_market.py`) | Yes | Yes | Yes (except `common_lib` `TrainingUnitCost`/`Time`) | **Synthetic-verified** | BYOD imports `common.xml` (`20` `ProductionTable` rows, `10` `Research/NbDays` rows, `SellingUnitCostRatio=1.25`, `InfantryValue=5000`, `AMDS=30B/730d`, `NormalResearchBudget=600M`); SDK `GUnitProductor` capacity (`log10(GDP/1e9) + 3*infra - 1`), `OnHold`/initial wait/tech bonus (`<=5x`), `90%` cancel refund, infantry manpower, `GResearchInformation` + `ResearchPartnership` (`+1%`), AMDS, tech-gated `create_design` with the same quotes as v7 imports, `train_unit`, and `sell_unit`/`buy_used_unit` (`0.75` rebate, hostility & weapon embargo gates, partial splits) via `SP2MilitaryAction` |
| Nuclear Gameplay & AMDS Strategic Defense (`sp2_nuclear.py`) | Yes | Yes | Yes (except `common_lib` circle-area blast helper) | **Synthetic-verified** | SDK `StartNuclearResearch` (`$25B`, `-55` global relations, `1095d`), `StartAMDSResearch` (`$30B`, `-35` global relations, `730d`), `IterateNuclearResearchLevel`, missile inventory & submarine assignment (`sp2_missiles`), `LaunchNuclearAttack` (war declaration, approval `-0.5`, target stability `-1.0`, first-user `-40` relations, two-stage AMDS `60%`/`50%` interception from `sp2_cfg_server.xml`), and `IterateNukes` (`infrastructure *= 0.9`, abstract regional/military casualties, save/load continuation) |
| Covert Operations (`SP2CovertSystem`, `SP2CovertAction`) | Yes | Yes | Yes | Native and production probes | 846 imported cells. See [interactive operations and limits](../spec/05_military_and_covert.md#interactive-covert-operations). |
| Autonomous country pilot | Opt-in | Yes | Metadata only | No | Independent policy, 730 days with 1 and 10 countries. Fiscal and diplomatic controllers share one lifecycle contract: accepted-action budgets bound bursts and refresh after one idle cooldown window, so prolonged equilibrium does not permanently disable adaptation; structured no-action diagnostics (`sp2_fiscal_review_diagnostics`, `sp2_diplomatic_review_diagnostics`) explain every silent review. Financial safeguards (debt guard, reserve headroom, tax-relief deferral) have explicit tested semantics, and the full-world cash-floor guard distinguishes untouched countries (must match control) from chosen policy trade-offs (judged by diplomacy neutrality vs the fiscal arm). See [Spec 06](../spec/06_ai_and_events.md) and [Port Parity Audit](../port_parity_audit.md). |


## Headless session boundary, 2026-12-17

| Capability | Evidence | Scope |
| --- | --- | --- |
| Standalone host registration | tests/test_session_boundary.py loads SP2 alone and checks for accidental Base and graphics imports | Structural and synthetic |
| Player authority, AI exclusion and deterministic checkpoint continuation | tests/test_sp2_p0_p1.py supplies application services to create and load | Synthetic integration |
| Public session services | src.shared.headless.HeadlessServices and HeadlessRuntime in the engine | Application supplies src.server.session.headless_services() outside module code |

The verification run passed 141 tests. This establishes no new reference-game
equivalence or BYOD content claim. Graphical SP2 setup remains pending.

## Native session lifecycle, 2026-12-17

| Capability | Evidence | Scope |
| --- | --- | --- |
| Module-contributed country selection and profile checkpoint discovery | tests/test_module_session_lifecycle.py and tests/native_client_smoke.py drive setup.country.* and setup.load.* through the live UI bridge | Native with synthetic input and production world |
| New game with server-validated selection and principal | tests/native_client_smoke.py clicks setup.new_game; server revalidates before authority | Native |
| Authorized command with confirmed authoritative effect | smoke RESULT shows DomesticAction `executed` and changed tax | Native |
| Save, menu return without authoritative world, exact restore | smoke asserts session None on menu and restored tax equals saved tax | Native |
| Session replacement and teardown without leaked processes | tests/test_session_lifecycle.py checks server pids leave active_children | Synthetic integration |
| Unauthorized country and AI impersonation rejection | tests/test_interactive_client.py rejects foreign country and AI actors | Synthetic integration |
| Runs without Base installed or imported | smoke FORBIDDEN list empty; tests/test_session_boundary.py | Native and structural |

The verification run passed 145 SP2 tests and 2622 engine tests. The Repowise
health ceiling gate refused analysis for workspace change size; all other
engine gates passed (ruff, basedpyright 0 errors, architecture contracts 13/13).

## Strategic map verification

| Capability | Evidence | Scope |
| --- | --- | --- |
| BYOD conversion | Two independent conversions produced identical PNG hashes | Stock local admin data and earth tiles |
| Geography | scratch/validate_map_geography.py, 2604 owned IDs, 2606 graph IDs, 2605 raster IDs including zero | Production save and engine decoder |
| Political rendering | GPU lookup readback for 2604 territories across 194 political owners | Native, before and after restore |
| Controls | Zoom 2.6 to 1.9, pan, stationary pick 1053, dense highlight, no drag selection | Arcade and ImGui |
| Replacement | Authorized tax change, save, return, fresh renderer, 50% restored, no surviving children | Native entrypoint |
| Performance | 16.710 ms median, 18.809 ms p95, 120 flip intervals after 30 warm-up frames | One 1280 by 720 run, no cross-machine guarantee |

See [conversion and reproduction](../spec/native_client.md). Cold conversion
measured 3.778 s separately. A cached audit measured 0.296 s for asset
resolution, 1.153 s for decode and validation and 2.291 s for world creation.
The earlier marker and rolling-frame measurements are superseded.
