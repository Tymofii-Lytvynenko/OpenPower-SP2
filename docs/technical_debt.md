## Free Play

- [Unit training](spec/05_military_and_covert.md#group-training-from-the-two-rosters)
  shows the server's current fallback prices and course durations. Compare
  the compiled schedule with observed charges and deadlines before claiming
  numerical equivalence. Keep mixed-grade confirmations and partial course
  progress covered when changing these values.
  [Imported training and deployment](spec/05_military_and_covert.md#imported-training-and-deployment)
  still needs original saves with active orders to verify record alignment
  and exact deadline behavior. The current fixtures use controlled copies.
  Active arena import is covered by `tests/test_mid_campaign_save_import.py`. Older orders already saved
  with incorrect deadlines cannot be dated reliably.

- [Cash offer entry](history/free_play_readiness.md#bilateral-cash-entry-and-review)
  supports whole dollars and repeated arrow steps. The outgoing native
  scenario verifies acceleration and release without draft submission.
  [Regional trade](history/free_play_readiness.md#regional-trade-and-continuation)
  supports political exchanges and mixed cash terms. The exchange leaves
  stationed groups in place. SDK `sp2_economic_event_handler.cpp` lines
  247–270 do not order a general withdrawal. A [paired route replay](history/free_play_readiness.md#return-after-passage-ends)
  now checks entry after the destination changes hands. The guest can
  leave by land or by [peaceful crossing](history/free_play_readiness.md#peaceful-crossings)
  when passage ends. Check timed protection and cases
  with different political and military controllers against an original
  replay. SDK `sp2_unit_mover.cpp` lines 773–846 leave several protection
  updates unspecified. Also check EvaluateTrade fairness
  bands, economic side effects and autonomous buyback triggers.
  [Technology trade](history/free_play_readiness.md#technology-trade-and-continuation)
  uses the target level's reference cost for comparison. Verify how
  GetTechValues accounts for the recipient's current research.
  The [incoming mail probe](history/free_play_readiness.md#incoming-cash-proposals)
  uses controlled server proposals. SDK Server/Source/sp2_trade_ins.cpp
  lines 13–87 describe an AI cash offer for a politically owned region
  held by another military. The SDK debt test permits only a negative
  closing balance, and the ordinary settlement leaves that occupation
  intact. Keep the [buyback](spec/04_politics_and_diplomacy.md#occupied-territory-buyback)
  out of political transfers pending evidence for its settlement.
  The research action at lines 98–102 lacks an implementation. This file
  does not establish autonomous cash-only offers.
- [Public order planning](history/treasury_and_diplomacy.md#public-sector-trade-orders)
  uses expected export volumes before actual fills. Verify import limits
  against a market-opening capture with matching demand, trade rules
  and expense components. In the [managed five-year run](history/treasury_and_diplomacy.md#five-years-with-synchronized-requests)
  206 of 772 basic service lines still received 5% or less. Investigate
  country-specific costs and revenue before changing program weights.
  [Country 58](history/treasury_and_diplomacy.md#reopening-after-debt-repayment)
  reopened infrastructure at 2.672% after qualifying in an idle month.
  Its other three lines stayed at zero. Check the duration of low
  allocations against actual receipts before changing the reserve.

- The global market now recomputes active demand before clearing. Check
  the separate regional loss pass in SDK `sp2_world_behavior.cpp` lines
  3010–3092. None of the eight local snapshots had a world surplus in
  any sector. In a controlled oversupply case, verify the total country
  divisor, political versus military control, the one-unit regional
  minimum and behavior with zero total economic health before relying
  on this mechanism for balance.

- Verify the individual IMF average-cost inputs and timing at a distribution
  boundary. The [current estimate](history/treasury_and_diplomacy.md#current-imf-eligibility)
  predicts most observed recipients, with five mismatches on day 344.25.
  The amount comparison still includes uncertainty about earlier aid and
  diplomatic standings. Separate the remaining cash error from this test.

- Compare [economic offers](spec/06_ai_and_events.md#economic-partnership-proposals)
  across shortages and partner pools. The [combined dues check](spec/06_ai_and_events.md#annual-capacity-for-partnerships)
  covers a synthetic double commitment. Verify a second observed pair
  whose economic weights shift between consent and settlement.
  The Luxembourg comparison measures one agreement. Group invitations,
  fallback markets and the alternative SDK planner remain unverified.

- Compare the timing, partner breadth, conditions and acceptance of
  development agreements with independent sessions. The current policy
  uses the diplomatic cooldown and seeks one partner at a time. Test
  other objectives separately before widening its allowlist. Check
  legacy managed saves after explicit reactivation.

- Compare research budget changes with the research window open and
  closed on an independent recording. The server projects spending from
  saved shares in both cases. Verify the treatment of unsupported saved
  characteristics and of zero balances when a country first gains
  access to another research branch.

- Foreign production now has player orders, settlement, cancellation
  and restored delivery. Compare the timing of concurrent exports and
  domestic requests against an independent recording. The forecast now
  includes competition at current capacity. Verify later diplomatic
  interruptions and changes in capacity during partial fulfillment.
  [Managed wartime purchases](spec/06_ai_and_events.md#wartime-equipment-orders)
  now use current treaty access. Verify supplier changes during a conflict.

- Free Play schedules nine economic events from the installed rates.
  The seeded hourly stream is independent of the original game. Compare
  event timing, eligibility, national cache refresh and competing
  categories with additional captures. The [regional diagnostic](history/treasury_and_diplomacy.md#regional-replay-and-event-attribution)
  uses inferred historical shocks. Keep those inputs out of gameplay.
  Only reports with known locations support Go to event. Compare the
  partial-day order of events and adjacent military, budget and election
  updates at batch splits before claiming exact callback timing.
- At day 344.25 the regional rerun leaves +810.274 billion excess cash.
  Country 184 alone accounts for +477.408 billion. All first five modeled
  settlements reconcile to their own ledger. Compare country 184's opening
  and closing balances and SDK credited imports against independently
  observed orders and other cash transactions before changing expenses.
  See the [country audit](history/treasury_and_diplomacy.md#regional-rerun).
- Six of eight captures contain differences between effective national
  output and controlled regional sums times the saved multiplier. Preserve
  both observations until the scheduled refresh. Verify production orders,
  market drops, economic events and government transitions against observed
  regional changes. Older checkpoints without raw volumes use the aggregate
  fallback. Reimport to start a new world with regional ownership effects.
- [Block 17](conflict_and_repayment.md) now exercises bankruptcy on installed
  country tables for player failure and AI continuation. Focused tests cover
  rollback, donor departures and occupied regions. The classification uses the
  registered Free Play pilot as the port's AI equivalent. Independent
  executable confirmation of that mapping, exact treaty deletion rules and
  the timing of projected receipts remains open.

- Empire distinguishes pending claims using the regional timer table.
  Verify the GSS map against a real save with a pending claim. The local
  day-zero file has none. Non-empty imported war lists remain unsupported.
  Verify the [estimated nuclear ranking](spec/05_military_and_covert.md#strategic-inventory)
  against a measured original ranking. The SDK omits `Megatons()`.
  Check changes to the stock and carrier links across additional saves.
  The imported total cannot prove launch readiness. Population growth
  remains unavailable in the thematic menu.
  Density and resource production
  require area and output inputs absent from earlier checkpoints.
  The SDK declares `GrowthRate()` but does not supply its getter body.
  Its setter writes the GDP indicator. Do not infer that the two maps
  have identical values or derive population growth from vital rates
  without checking migration and timing against observations.
- [Production investment](spec/03_economy_and_budget.md#player-investment-in-production)
  charges OpenPower's one-year estimate. Compare all five percentages with
  observed prices because `sp2_dcl_interface.h:133` declares the cost
  without its body. Verify the timing of the SDK world production cache,
  the separate raw-volume history marker and the cost when regional
  control changes between country turns.
- Native Move prefers directed land edges and falls back to peaceful or
  [supported wartime crossings](history/free_play_readiness.md#wartime-crossings).
  [Managed crossings](history/free_play_readiness.md#managed-crossings) hold a
  qualifying idle fleet for pending orders. Check the unavailable SDK
  reachability predicate and fleet assignment priorities against original
  replays. The [departure forecast](spec/05_military_and_covert.md#managed-crossings)
  checks committed friendly stops. It cannot predict later interceptions,
  merged fleet values or new orders. [Distant support](history/free_play_readiness.md#distant-fleet-support)
  uses one spare fleet and one designated water vertex per destination.
  Check the fallback against independent play, including the choice of
  a different coast when several regions share one water vertex.
  Compare the SDK's pairwise fleet distance test, group valuation and
  separate orders from a multi-selection with an executable replay.
  Check route preference, interception and field presence during
  transport against a reference replay. Parked readiness uses the SDK
  delay. One day per region entered
  is provisional. Verify MilitaryMoveDelay, MilitarySpeed, special
  crossings and sea travel against SDK evidence. Naval Move currently
  takes four days per water leg after readiness. Earth Merge preserves
  separate records on land and at sea. Verify same-design compatibility
  and the native fleet merge gesture.
- Land Attack works for deployed targets in territory they control.
  [Fleet Attack](spec/05_military_and_covert.md#fleet-contact) binds
  combat to the participating fleets. The server resolves interior passes
  at closest approach. Check the original sampling cadence, contacts
  when hostility starts inside the radius, coalition intervention, neutral
  bystanders and ally treaty rupture.
- [Offshore orders](spec/05_military_and_covert.md#offshore-orders) use
  the closest recorded site. Verify the original random site selection,
  sea timing, conflicting occupation and battle loss attribution for
  targets already in combat. Legacy checkpoints without the site table
  cannot issue these orders.
- Battle_Window supports manual posture and country withdrawal.
  The globe uses the engine battle effect. The installed client configuration
  refers to Battle32_0000.ifl, absent in the tested installation. Older
  encounters without saved coordinates use a live estimate that can move
  after reinforcement or withdrawal. Original animation and climate
  overrides remain incomplete. The module resolves a round per military update including calendar splits.
  Confirm weapon firing intervals and combat duration against independent
  evidence. Earlier checkpoints can lack the detailed combat tables.
- Native checks cover ten pending proposals and two active embargoes
  against one peaceful target. Seven partnership types now have managed
  replies. Both [joint embargo types](history/free_play_readiness.md#joint-embargoes)
  have restored-world tests. Verify weapon embargoes in the native editor,
  the SDK side A comparison against an independent reply and a target with
  multiple military allies. The US replay withdrew from NATO and verified Canadian
  approval, a native order and delivery. Check shipment under competing
  orders and loss of authorization during production in the installed world.
  A separate thirteenth shortcut exercises a
  bilateral declaration, replacement on pause and mutual peace. Verify
  coalition recruitment and original activation timing. The two Join
  buttons have native coverage with an arranged third-party conflict.
  Two more shortcuts request debt relief and offer to assume debt.
  Military withdrawal has a native checkpoint with a staged peaceful visit.
  Verify the original activation predicate and allied strength weighting.
  Wartime withdrawal requires naval support for water crossings.
  Withdrawal from active combat via treaty remains unsupported.
  The separate Battle window handles combat retreat.
  [Region liberation](spec/04_politics_and_diplomacy.md#region-liberation)
  shares control updates with capture and recapture. A controller change
  cancels the matching [annexation](spec/04_politics_and_diplomacy.md#regional-annexation).
  Verify the inferred unilateral declaration and reserve transfer against
  the target executable. Complete conquest needs a separate atomic transition
  for the losing country's obligations, forces, assets and player identity.
  Check capital relocation against the original graph and city ordering.
  The current ranking uses angular distance and an exact square root in
  place of the SDK approximation. Very close scores may resolve differently.
  Verify the MultiMOD stability cap against the target executable before
  treating it as a general rule. Government transitions remain disabled.
  Verify the original one-time classification, group refusal semantics
  and signed affordability comparison before claiming exact parity.
  [Delayed intervention and passage](spec/06_ai_and_events.md#defensive-participation)
  now use scheduled reviews. Compare intervention timing in simultaneous
  conflicts, strategic asset valuation and refusal retries against observed
  play. Older checkpoints without a declaration observation do not infer
  past opposition from today's military strength.
  Validate [foreign peace positions](spec/05_military_and_covert.md#managed-peace-positions)
  against observed war decisions, especially GQuick draws, unit valuation
  and exact review timing. Older wars without declaration dates require
  manual changes. Unknown positions never count as consent.
  Compare [field defense](spec/05_military_and_covert.md#managed-field-defense)
  against observed group choices, force valuation and timing in several
  simultaneous wars. Measure planning costs for large armies and
  disconnected fronts. Test contested relief across changing alliances.
  Compare [regional contact](spec/05_military_and_covert.md#contact-and-military-control)
  with the SDK distance checks and observed simultaneous movement.
  Confirm the last-positive-group rule in a coalition victory against
  the executable. Group valuation and cross-border proximity remain open.
  The [globe bindings](ui_port_inventory.md#free-play-bindings) cover
  participant and observer clicks, three co-located groups and three
  belligerent groups near region 1090 at three zoom levels. Dense globe
  counters still overlap visually. Verify larger clusters and physical
  HiDPI. Box zoom uses the current camera projection.
  The SDK used a different field of view. Compare framing near the limb.
  Verify other targets and responses. Compare defensive participation with independent
  observations and recover strategic valuation before counting that signal.
  Replay a peaceful stop in an access partner's territory in the original
  game to resolve the difference between GST 100644 and the SDK mover.
- [Foreign research missions](spec/06_ai_and_events.md#foreign-research-missions)
  need independent observations of target choice, frequency and
  reassessment after transit. Check the SDK target scan against
  multiple simultaneous rivals. Other mission initiatives and
  automatic cell replacement remain open.
- The foreign administration command and optional launch setting have
  no verified original setup control. Player advisers
  stay off. Long-run policy balance and behavior during wars need evidence.
  [Withdrawal decisions](spec/06_ai_and_events.md#reviewing-current-memberships)
  cover four types. Verify the frequency, order, pressure initiatives,
  remaining types and final dissolution of inactive agreements against
  observed sessions. The long-run alliance example predates this change.
  The [managed Greece replay](history/free_play_readiness.md#five-years-with-greece-under-manual-control)
  shows an uneven cost per 90 days. Separate server work, checkpoint
  overhead and native input latency before drawing a scheduling conclusion.
  [Batched membership reviews](history/free_play_readiness.md#membership-review-performance)
  reduced three first-year day costs to 601–707 ms. Profile the rest of
  the turn and the later war-heavy intervals before changing the clock.
- A source democracy has no matching type 9 incumbent. Preserve the source
  roster until the inconsistent leadership record can be resolved. Older
  checkpoints without elapsed election dates do not schedule new ballots.
- The eight most recent treasury settlements per country are diagnostic
  data. History_Window shows daily player indicators. Its Budget series
  uses annual ledger balance. Check remaining SDK indicators against the
  source before making them available.

- The HUD shows accepted minutes. Domain updates still settle in complete
  1,440-minute intervals from the starting cursor. Compare within-day order
  effects and original game pacing separately before changing that contract.
- [Repowise decision `32db3777`](spec/07_roadmap_and_reusability.md#approved-sequencing-decision)
  defers dedicated optimization until all approved game features are implemented and verified.
  Compare [fresh and restored IPC samples](capability_verification_matrix.md#high-speed-free-play-probe)
  separately. The N-01 mean headless day test does not bound slow days, command
  receipt, snapshot delivery or render intervals. Keep the 100 ms server budget
  visible when evaluating the full managed workload.
- The identity details dialog has been replaced by the status selectors
  in the two Internal_Laws group tabs. The remaining legacy window call
  sites without an explicit GML template include demographics, political overview, economic details,
  three inspection views, console and help.
  Options_Window now supports staged autosave settings and existing display
  choices, the local display name and server-authorized AI aggressiveness.
  Legacy renderer detail and
  sound channels still need corresponding runtime support. F1 does not
  establish a link to Tutorial_Window. Trace each action to its original
  window or SDK menu before extending it.
- Before the first ranking refresh, 103 of 114 recomputed treaty candidate
  sets equal their saved sets. Investigate the 31 differing country/treaty
  pairs across 11 agreements. All active members meet the initial conditions.
  Corrected unit quantities preserve membership on the first refresh.
  Military ranks still differ for 22 of 194 countries. Check the remaining
  valuation inputs separately. Legacy checkpoints cannot distinguish
  old imported conditions from player-authored conditions.
- Foreign aid balances across donors and recipients. The spending base
  still uses modeled expenses, and historical cash attribution remains open.
- The [ranked funding policy](spec/06_ai_and_events.md#ranked-free-play-budgets)
  uses a local twelve-review rotation. Verify decision times, realized
  costs and stopping points with observations around actual budget orders.
  The eight existing saves show net changes between irregular endpoints.
  They cannot certify an AI iteration period or a mid-review ledger.
  [Earlier reopening](history/treasury_and_diplomacy.md#reopening-between-annual-reviews)
  removed 19 zero lines in the year-six comparison, with a median of
  0.3203% funding on those lines. Both branches still had 215 lines at
  or below 5%. Check the size and duration of first cuts, service quality
  and debt across other starting worlds before default activation.
- [Treaty creation](history/free_play_readiness.md#treaty-text-and-membership) now
  uses the installed descriptions and the single- and double-entry rows.
  The [eligible-country and pressure lists](history/free_play_readiness.md#treaty-eligibility-and-pressure)
  now use their installed rows. Check the remaining eligibility differences
  independently of the layout and verify how foreign countries react to
  sponsorship before relying on pressure to predict acceptance.
  Older checkpoints have no description catalog. Check each description
  against the actual mechanics before treating it as a guarantee. The
  local market uses active treaty members and any explicit older
  restrictions. The stock day-zero save has no weapon embargo to compare
  with its serialized matrix. [Economic embargoes](history/treasury_and_diplomacy.md#commodity-embargo-replay)
  now affect goods. [Per-fill import credits](history/treasury_and_diplomacy.md#import-credit-replay)
  improve fixed-order results across all eight captures. In independent
  continuation, [three countries](history/treasury_and_diplomacy.md#order-timing-through-day-344)
  account for 57% of day-344 trade receipt error. Compare opening order
  books, actual fill sequence and private capacity for IDs 24, 81 and 184.
  Verify combined rates at or above 100% against the original setter
  before changing the bounded behavior.
- In one 150% probe, the pause landed exactly at a day boundary with zero
  pending minutes. The partial-day test now waits for the authoritative
  pending counter to reach the interior of a day before requesting pause.
  Keep exact restored clock equality.

## Phase 4.1 review on 2026-12-19

- One emulated 150% DroidSans process exited nonzero after the success
  marker in a pyglet Win32 COM callback. Retain both the callback trace and
  process status if repeated. A clean Unifont run does not establish a fix.
- Unifont is installed locally through the module font slot. Verify glyphs,
  shaping and compact layouts with translated catalogs. Long party names
  can require horizontal scrolling even with status columns first.

This section supersedes older launch, map and lifecycle blockers below.
Keep the [authored panel inventory](ui_port_inventory.md) as the port checklist.

- All 36 IDs render. The [inventory](ui_port_inventory.md) records partial
  bindings and the remaining workflow gates. Registration does not establish
  pixel parity, equivalent drilldowns or complete mutation support.
- F3 saves committed values. F4 opens the profile checkpoint picker. F10
  returns to setup. Clicking Save opens the named slot picker. F2 chat
  stays disabled in single player. The original pause menu remains deferred.
- The decoder preserves raw SDK military statuses. The former simulation
  wrote 2 for Ready and 4 for Attacking. Those codes also occur as valid
  SDK Fortified and InDeployement records. Earlier checkpoints contain no
  per-row provenance. Preserve raw values and avoid global renumbering.
  Older simulated groups can consequently change interpretation on load.
- New recruitment needs the saved military manpower allowance. Missing
  allowances on older profiles cannot be inferred from working-age totals.
  [Unscheduled population changes](spec/05_military_and_covert.md#population-changes-outside-the-daily-update)
  reconcile the age, language and religion totals and the production ledger.
  The exact redistribution of individual groups needs independent comparisons.
  [Regional reserve changes](spec/02_demographics_and_infra.md#recruitment-allowance)
  include aging, mortality and separate civilian losses. Verify the local
  zero floor against a depleted original reserve. The setter body is
  unavailable in the SDK and the regional transfers retain deterministic
  rounding. The first
  14.46-day installed snapshot changes the allowance for 147 countries,
  but those totals also reflect orders and cannot isolate either effect.
  Partial market sales conserve missile counts
  proportionally. Exact split behavior and reserve stack merging remain
  unverified. A submarine with assigned missiles cannot be transferred.
- [Annual roster expenses](spec/05_military_and_covert.md#annual-roster-expenses)
  preserve imported expenses outside each v7 roster change. Reconcile
  residuals such as strategic stockpiles and check large reductions
  against low source quotes. The local zero floor and carried remainder
  keep cancellations reversible at unchanged rates. Verify successive
  changes across development updates and the source treatment of deficits.
- New v7 worlds supply real design prices and production inputs. Stock domestic
  infantry ordering and cancellation now have a native server round trip.
  A native partial purchase from the installed used market and headless
  embargo, withdrawal and settlement tests passed. Exercise competing
  buyers, a [capacity interruption](history/free_play_readiness.md#interrupted-production)
  driven by the running economy and a fresh model
  preview from local assets. [Imported production orders](spec/05_military_and_covert.md#imported-production-orders)
  resume in fresh v7 worlds. Obtain original captures with partial
  shipments, foreign orders and holds to complement the synthetic cases.
  The two installed late orders finish a day earlier than their original
  cached forecasts. Compare actual deliveries before changing scheduling.
  Earlier OpenPower checkpoints cannot recover previously omitted orders.
  Disband now cleans listing, training and empty-group references. Check
  mixed-group movement. The legacy Unit_List_Window binds btnMerge, but
  Unit_List_Window_New has no such control. The globe handles merges.
  Group split currently excludes partial stacks with assigned missiles.
  Capital deployment dispatches each eligible selected reserve separately.
  [Strategic reserve delivery](history/free_play_readiness.md#strategic-reserve-delivery)
  uses design prices for the added inventory's upkeep until the reference
  StrategicForces method can be verified. The per-command memory guard
  limits expansion to one million inventory rows. Imported positions
  remain unknown. Readiness, launch confirmation and submarine allocation
  are separate gaps.
  [Land reinforcement checks](history/free_play_readiness.md#reinforcements-after-a-change-of-orders-or-capital)
  cover a queued departure and recovery after loss of the last region.
  Check simultaneous arrivals for large selections during a battle.
  The first indexed graph vertex is a proxy for a regional capital.
  Compare it against independently observed capital positions.
  Map drops snap to verified graph nodes. Check the controlled coast
  approximation against the original player eligibility rules, and verify
  ballistic submarine loadouts before adding automatic missile allocation.
  Check foreign placement against the source random stream and exact
  distances. Legacy OpenPower slots without the complete sale inventory
  cannot safely mobilize foreign reserves. Used, partner and domestic
  orders and automatic ground, air and naval design selection are covered
  on fresh imports or controlled fixtures. Verify allied force totals,
  branch ranks and source model names before widening procurement. The
  naval planner excludes occupied foreign coasts. Compare receiver loss
  and simultaneous reinforcement against independently observed orders.
- Legacy unit_type remains the original byte 5 for compatibility. New imports
  supply unit_type_id and display_type_id from byte 28 and SDK prices from the
  twelve serialized levels. Existing checkpoints are not repriced. Consumers
  of the richer data include ranking and combat lookups. Compare long-run
  outcomes separately before claiming simulation parity. The synthetic custom
  design valuation path remains outside stock import verification.
- Nine flag edits and group status changes have a player contract. Verify
  anarchy, regime transitions and election overrides separately. The local
  SDK calls RelationBetweenGovernmentType and declares it in
  includes/common_lib/sp2_data_access_layer.h. The supplied C++ sources
  do not define the lookup. The installed DATABASE.GDB has 28 application
  tables. GVT_TYPE contains ID and NAME_STID, RELATIONS contains country
  columns 1–194, and common.xml supplies no transition matrix. The sparse
  GVT_TYPE_RELATIONS in systems/sp2_diplomacy.py cites day-0/day-15 save
  comparisons. Unlisted pairs default to zero there. No independent,
  controlled source-game transition was available to verify those defaults.
  Do not reuse them as proven constitutional effects.
  SDK sp2_data_control_layer.cpp ChangeGovernmentType selects leadership,
  resets party legality and power, can downgrade multiparty democracy and
  schedules an election four years out. ChangePoliticalPartyStatus can
  change the regime. ChangeCountryStability checks both current and expected
  stability plus law effects around 0.10 and 0.20. Before enabling either
  selector, verify eligibility and tie these effects, martial law, capital,
  bilateral changes, history and news to one rollback boundary. Existing
  partial edits do not reproduce all those consequences.
- Research funding and [cell missions](spec/05_military_and_covert.md#interactive-covert-operations)
  are writable. Check the [graded setup durations](spec/05_military_and_covert.md#initial-cell-training),
  charge and refund timing, Shift ranges and the complete history feed
  against reference saves. The public setup quote does not establish
  when the original server charges the owner.
  [Incoming results](spec/native_client.md#mission-mail) use Mail even
  while Covert Actions is open. Confirm immediate delivery, original
  news categories and the shorter blamed-country layout in a native run.
  Government replacement still needs verified atomic bilateral effects.
  Player design names, levels and production use the source specification
  column. The visual assembly column still needs licensed model parts,
  textures and a persisted variation contract. Keep strategic payload selection and
  multi-asset transfers gated until their data and settlement contracts exist.
- Climate strings come verbatim from installed localization
  apart from surrounding whitespace. Some entries are fragments.
- Two setup probes exposed an input synchronization problem. A bridge
  dispatch receipt alone did not prove a new setup view had selected a
  country or checkpoint. The probe now waits for setup layout and verifies
  each selected value before clicking Start or Load. It does not force the
  selection, retry the click or skip the receipt check.
- Resolved the emulated 125% queue miss. Both input paths reached logical
  (778, 222) and ImGui reported resized_column 4. Header-only resize handles
  let the body select the row at that same point. A physical HiDPI display
  and heavily scrolled, partially visible rows still need independent review.
- The first 150% baseline missed the initial B shortcut. A fresh run passed
  before any edits. The probe now waits for stable HUD and setup controls.
  Separate 150% runs also missed the first constitutional Apply, ECO after
  dismissing news, B again, and a suffrage draft after returning from
  migration. Waiting for an enabled Apply detects missing draft changes
  without re-clicking. At 150% interleaving desktop Ctrl and pointer events
  reproduced missed shortcuts and clicks. The dedicated smoke now isolates
  ImGui event submission. The original failing frames lack traces, so their
  individual causes remain uncertain. Verify interactive use on physical
  HiDPI hardware. Keep single dispatch and visibility checks. After inspecting
  Iran, picker auto-scroll can hide Home. Scroll to the top and wait for the
  visible control before clicking. Compact HUD segments and long party names
  still need legibility checks.
- DEM and MIGRATION expose current effective flows. Verify the historical
  definitions and any intermediate border levels against source evidence.
  Political pressure is a current value only. Verify occupation transitions
  with a real split-control save and check large inspector tables interactively.
- At 1280x720 the 120-interval p95 rose from an earlier 20.358 ms to
  24.356 ms without concurrent verification. The expanded smoke measured
  25.977 ms at 100% and 30.531 ms at emulated 150%. Investigate frame pacing with a
  paired comparison and per-frame telemetry before claiming no regression.
- Preview masks are computed from the full picking raster once per changed
  selection. Profile large countries separately from steady-state globe rendering.
- Checkpoint, authorization and map tests do not establish long-running campaign
  pacing. Phase 4.2 must show fixed-step scheduling, save/load equivalence
  including fractional days, rejection of unauthorized controls, and separate
  server tick and render timings. Autonomous execution stays off.
- The compact 150% probe exposed the extended Economic Health page falling
  back to the source window on host close, obscuring Budget. The host close
  now follows the dirty-draft path. A local page close still returns to the
  source view. Exercise both transitions independently.
- A physical high-DPI monitor remains unverified. The native smoke test can
  override monitor metrics on the real GL framebuffer. Verify OS text scaling,
  monitor changes and smaller logical viewports separately.
- Keep the Repowise oversized-range adapter under review on engine tool upgrades.
  The current health gate warns about long methods and explicit subprocess
  security annotations. The engine type baseline still reports legacy warnings.

## SP2-first native milestone, 2026-12-17

[Native contract](spec/native_client.md)

Native startup now bypasses strategic setup. First validate a contributed
country and checkpoint chooser across profile changes. Then restore territory
rendering and picking through generic map services. Verify scheduling and AI
authority before time controls, HUD or more windows. Income is the only adapted
budget section. Full visual parity, campaign timing and mixed simulation
extensions remain unverified. Base maintenance is deferred.

# Fidelity Gaps and Technical Debt Register

Explicit records only. Nothing here is hidden by the endurance results, which establish stability, determinism and performance, not original-game parity or gameplay quality. IDs are stable and referenced from other documents. See the [Port Parity Audit](port_parity_audit.md) for the complete SDK 1.5.7 domain, AI, UI, and BYOD comparison.

## Fidelity gaps (behavior differs from, or is unverified against, the original game)

| ID | Gap | Evidence | Status |
|---|---|---|---|
| FG-1 | Treasury residual | [Block 12 campaign comparison](history/treasury_and_diplomacy.md#block-12-campaign-comparison) | At 344 completed days, US balances exceeded observations by 41.940B with management off and 40.072B with it on. The budget ledger separates 21 postings from other movement. Original transactions remain unknown. |
| FG-2 | Approval | [Block 12 campaign comparison](history/treasury_and_diplomacy.md#block-12-campaign-comparison) | Final US approval exceeded the observed value by 2.4384 percentage points in both arms. Across 194 countries the median absolute error fell from 5.2764 to 2.2234 points with management enabled. |
| FG-3 | Bilateral relations | [Block 12 campaign comparison](history/treasury_and_diplomacy.md#block-12-campaign-comparison) | All 18,721 pairs matched by ID. With management enabled the final median error fell from 1.250 to 0.827 points while the mean rose from 1.439 to 5.054. Investigate the largest pair errors before drawing conclusions about policy. |
| FG-4 | Historical fixed charges | [Reconciliation](capability_verification_matrix.md#historical-fixed-charges-fg-4) and `tests/production_treaties.py` | Current first settlement reconciled by payer. Historical totals recovered. Component attribution unavailable without paired endpoints. |
| FG-5 | Military score | `tests/test_rankings_missile_value.py` and `tests/production_treaties.py` | Resolved. Unit and missile values preserve all 194 active day-zero ranks, including after the first day. |
| FG-6 | Opt-in controller scope | [Controller inventory](port_parity_audit.md#3-ai--ehe--audit-of-the-7-q-07-heuristic-modules) and [Block 12 review counts](capability_verification_matrix.md#block-12-verification) | Across 731 days, 193 fiscal controllers completed 4,690 reviews and issued 918 accepted decisions. Thirty-one days of restored decisions matched uninterrupted play. Policy quality still needs separate evidence. Autonomous constitutional changes remain deferred. |
| FG-7 | Geographic condition value 0. Some territories carry `continent_id` or `geo_group_id` equal to 0 after the BYOD join; whether this is the SDK "Undefined" value or unmapped regions is unverified. | `world()` output: continents 0..5, geo groups 0..14 | Open, low |

## Technical debt (implementation and verification)

| ID | Debt | Impact | Planned |
|---|---|---|---|
| TD-1 | The cash-neutrality assertion compares with 1 percent of tax, not with a causal model. It reports legitimate treaty effects as failures and would also miss real harm at large economies. | Verification noise and blind spots | **Implemented (P0)** in `sp2_importer/causal_cash.py` (`classify_cash_neutrality`, `verify_hard_fiscal_safeguards`): enforces confound gate (identical fiscal traces), diplomacy-only isolation arm, ledger attribution + ablation, `explained`/`unexplained`/`confounded` reporting, and unconditional hard solvency/reserve/validity safeguards. |
| TD-2 | No production world provider. Full-world construction exists only in the test helper `tests/world_endurance.py::world()`. | Blocks new game | **Implemented (P1)** in `modules/sp2/world_provider.py` (`build_sp2_world`, `validate_sp2_world`) and `modules/sp2/session_host.py` (`SP2HeadlessSession`). |
| TD-3 | The 7-arm and 8-arm trials are not part of `quality.ps1 verify`; they run only on demand (about 3 minutes and over an hour). | Regressions found late | **Partially mitigated (`Q-06`)**: CI runs standalone suites. The managed multi-year and 7/8-arm trials remain opt-in outside `quality.ps1 -Mode verify`. |
| TD-4 | Systems emit no events. Results exist only in per-tick globals. | Blocks feedback | **Partially implemented (`Q-04`)**: `modules/sp2/domain_events.py` introduces typed `DomainGameEvent` contracts (`SP2CheckpointMigratedEvent`, `SP2BudgetSettledEvent`, `SP2ElectionHeldEvent`, `SP2WarDeclaredEvent`); migrating remaining systems off per-tick globals remains open. |
| TD-5 | Development, economic and public entry reviews account for active dues and simple bilateral sponsor commitments. Other proposals in the separate diplomatic pilot retain a debt safeguard. | Budget checks differ by proposal type. | Compare predicted and settled costs for each new autonomous offer category. Keep human acceptance under player control. |
| TD-6 | `world()` previously passed `require_geography` conditionally, so a changed `REGION.tsv` layout would have dropped geographic conditions silently. Fixed during this assessment (`require_geography=True`). | Silent-skip class of defect | **Resolved (P1)** — `build_sp2_world` enforces `require_geography=True` and is regression-tested in `tests/test_sp2_p0_p1.py`. |
| TD-7 | Treaty table rewrites are O(table) per action (nested list columns). | Scales with treaty count | Only if profiling in live play demands it |
| TD-8 | `@atomic` relies on handlers not mutating three shallow-bound globals in place (`sp2_controllers`, `sp2_controller_countries`, `sp2_relation_inputs`). | Future handler hazard | **Resolved (`Q-04`)**: `modules/sp2/transactions.py` now uses public `GameState.create_checkpoint(shallow_global_keys=...)` + runtime `_verify_shallow_guards` (raises `RuntimeError` on in-place mutation), and `tools/architecture_check.py` bans private `_table_revisions` access. |
| TD-9 | Fail-open default in `authorized()` when grants are `None`. Appropriate for headless fixtures, unsafe for a game. | Player could command any country | **Mitigated at session boundary (P1)** — `SP2HeadlessSession` always installs non-`None` `sp2_controller_countries` and rejects non-owned commands. |
| TD-10 | `sp2_*` schema registration previously covered only 7 tables. | Engine schema normalization and save migrations could not see the rest | **Resolved (`Q-02`)**: all 43 authoritative `sp2_*` tables registered in `modules/sp2/schema.py`, versioned checkpoint migrations added in `modules/sp2/migrations.py`, and Firebird `COUNTRY.activated` normalized to `Boolean` in `sp2_importer/normalizer.py`. |
| TD-11 | Resolved in 14.3. | Orders and treaty management expose the four missing controls. | [Checks and reload evidence](capability_verification_matrix.md#143-military-and-treaty-controls). |
| TD-12 | Resolved in 14.3. | Three player operations now pass interactive validation. AI mobilization and abstract retreat remain gated. | [Command audit](free_play_command_audit.md) records the human equivalents. |


## Session composition, 2026-12-17

Closed the direct Engine, DataLoader and SaveWriter imports in sp2.session_host.
Callers must now supply services explicitly to create and load. At application
startup obtain them from src.server.session.headless_services(). The module uses
only src.shared.headless contracts for these operations. The low-level
build_sp2_engine helper is retired. Do not add a module-global default host.
A graphical client entry point and a read-only inspection adapter remain open.

## Native lifecycle follow-ups, 2026-12-17

- `repowise health check` exits 2 because the workspace change set exceeds its
  300-file two-sided analysis ceiling; this is environmental, not a finding
  against these changes. Every other engine gate passed in the same run.
- `ModuleSetupView` lists every active country as a button inside a scroll
  child; a search filter is deferred until country display names exist.
- The setup preview snapshot is cached at first boot; countries are static per
  profile, so refresh is unnecessary today. Revisit if modules gain dynamic
  candidate countries.

## Strategic map follow-ups

The 362-ID gap is resolved. See the [geography audit](spec/native_client.md).
Some small territories occupy one pixel. Verify accessibility at different
DPI and zoom levels before relying on pointer-only interaction. The existing
Budget window obscures the initial globe until B toggles it. Cold conversion
runs during gameplay entry and can be moved to provisioning using the CLI.
Recheck GPU memory and frame intervals at higher resolutions. Stock database
and live save membership differ at Antarctica and Vatican. Keep the explicit
diagnostic until independent source revisions establish different membership.
