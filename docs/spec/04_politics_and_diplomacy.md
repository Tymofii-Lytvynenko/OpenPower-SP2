**Latest validation** [Treasury and relationship investigation](../treasury_and_diplomacy.md) supersedes the frozen-pair results. BYOD target convergence is active. NobleCause member-pair gain corrected to the SDK's twice-per-shared-treaty scan. Discrete diplomatic events (`IterateLossRelationsFromPressure`, government-change relation deltas) are now integrated with duplicate-safe persistence; pressure members are absent from all eight captures, so the pressure pass has no observable reference effect. Autonomous diplomacy remains disabled.

# Spec 04 — Politics, Diplomacy, Relations & Treaties

## Bilateral history

The original `Relations_Window/frmInner/frmRelations/UIGraph` displays the
two selected countries on a fixed scale from −100 to +100. The summary
shows the current score. The graph shows up to 20 weekly observations,
oldest on the left. A new observation can lag behind the current score.
Changing the inspected pair performs no command.

The v7 save stores 20 symmetric matrices, newest first. The lower triangle
excludes the diagonal. For one-based IDs a < b the value is at offset
`(b − 1) × (b − 2) / 2 + a − 1` in each sequence of 32-bit floats.
The saved next update day distinguishes unused slots from observed zeroes.
The SDK loop excludes the last ID. All eight local USA saves had an empty
final block of 193 values. Imported pairs involving that ID remain unknown
until the module observes them. The standalone database history modifier
is a different field used for the convergence target.

The diplomacy system records the settled score on its existing weekly
schedule. A single bulk update spanning several deadlines supplies only
one observed score. Older checkpoints start collecting at their next
scheduled update. The table stores at most 20 float columns and both
country IDs. Reordering the current relation table cannot swap histories.

SDK 1.5.7 references

- `includes/common_lib/sp2_constants.h` lines 1328–1331
- `Server/Source/sp2_data_access_layer.cpp` lines 2471–2505, 2728–2732 and 2969–2973
- `Server/Source/sp2_data_control_layer.cpp` lines 7515–7538
- `Client/Source/sp2_relations_window.cpp` lines 40–69 and 142–144

See also [managed replies to the player](06_ai_and_events.md#replies-to-player-partnerships).

## Free Play elections and responses

The Internal_Laws organization list uses the legal status of each party
unless it is in power. The SDK sends a separate display status of 3 for an
incumbent (server sp2_politic_event_handler.cpp lines 133–146). The
client shows the name, percentage and status. For government type 8,
show only incumbents on the type 9 roster. For other regimes use the
corresponding roster (client sp2_internal_laws_window.cpp lines 695–742).
This filter cannot change eligibility or the saved legal status.
The former country title shortcut and its party ideology column had no
corresponding control in Country_Information_Window. Party selection at
setup and party inspection during play are separate SDK workflows.

The v7 importer decodes `next_election` as a calendar value with 31-day
slots and tenths of seconds (Hector/golem_date_time.h). A fresh world
with a recognized zero date stores `next_election_day` in elapsed days.
Old checkpoints without that field keep their saved behavior. No date
is inferred for an invalid or missing source value.

The politics system checks active regimes 8 and 9 at simulation updates.
It uses the type 9 ballot, ignores status 2 for voting, and preserves
the separate historical party rosters. The following term starts at
execution and ends four calendar years later, clipping February 29 when
necessary. See SDK 1.5.7 Server/Source/sp2_world_behavior.cpp lines
2853–2877 and 4326–4410. A missing or conflicting incumbent or a ballot
without votes produces no leadership change and no result record. Keep
up to eight results per country. A result does not authorize a change
of government form or a player election override.

Every completed ballot adds a public [political report](native_client.md#public-event-log),
including a reelected incumbent. SDK 1.5.7 sp2_world_behavior.cpp lines
4409–4419 supplies the party name key. The election history also retains
the capital coordinates for the event. Older five-field histories append
new data with nulls on the older rows. Missing historical names fall back
to the recorded party ID and no present-day capital is substituted.
Mail still shows only the player's own election results.

The raw imported world has no autonomous controllers. New interactive Free
Play enables foreign management by default, with a manual off option. In
managed sessions, only explicitly registered non-player countries review fiscal
policy and respond to player-originated proposals. The policy uses 30-day
reviews staggered by country, existing fiscal guardrails and differentiated
profile weights. Cash-only trades require an affordable net gain for the
recipient. Peaceful treaty responses use the existing policy with observed
relations, membership conditions and war checks. This is an independent
sandbox policy. Managed countries may volunteer for defense and reconsider
[peace positions](05_military_and_covert.md#managed-peace-positions)
on scheduled country turns. New managed rosters also evaluate
[foreign declarations](06_ai_and_events.md#foreign-declarations)
and [alliances](06_ai_and_events.md#foreign-alliances). The last 128 committed trade, treaty and war
responses share the transaction with their outcome and a persistent sequence.

- **SDK Reference**: `GWorldBehavior::Iterate_Gvt_Approval_Expected`, `Iterate_Gvt_Stability_Expected`, `Iterate_Corruption_Expected`, `IterateForElections`, `IterateTreatiesSuspension`.
- **Source Tables**: `GVT_TYPE` (9), `PARTIES` (2,143), `STATUS` (7), `RELATIONS` (194 × 195), `TREATY` (114), `TREATY_MEMBER` (5,017), `TREATY_CONDITION` (218).
- **Dependencies**: Spec 01, Spec 02, Spec 03.
- **Verification**: Approval/stability bounds `[0, 1]`, symmetric/asymmetric relation bounds `[-100, 100]`, treaty membership integrity.

## Internal law reports

SDK 1.5.7 `sp2_data_control_layer.cpp` lines 664–812, 989–1138 and
5391–5474 distinguish changes to language and religion status, ordinary
legalization and prohibition, and limited or unlimited children.
Both the single-field compatibility route and the Internal_Laws batch
publish each effective change once, in application order. The server
retains the country, policy, optional group ID, old and new values, game
minute and available capital position in the bounded political event log.
Event_Log resolves group labels from the user's data. The personal receipt
stays in Mail. Reapplying an identical batch does not issue more news.

Demoting a group invokes the same immediate stability transition guard
as a party change. An unavailable government transition or an incomplete
affected relation cancels the entire batch, including any earlier news.
Apply bilateral changes in sequence and clamp after each one. A late
opposite change must take effect even at a relation limit.

Run `python -m pytest -qs tests/production_internal_laws.py` with the
installed world. For the native check, set `OPENPOWER_NATIVE_EVENTS_ONLY`
to `laws` and run `tests/native_client_smoke.py` from the engine directory.
The test exercises an Afghan language and suffrage edit, quick save, return
to setup, load on pause, political filtering and camera navigation.
The stored events are local records. Separate SDK History_Window graph
markers and independent numerical equivalence remain unverified.

## Political party status

The direct domestic order and Internal_Laws batch both require the
country's current roster, a unique legal incumbent matching the recorded
leader, and a different party with a known status and support share.
Alternate government rosters cannot be used to reach a hidden party.
Single-party democracy exposes only the incumbent in Internal_Laws.
Reducing the legal multiparty roster to one would trigger a government
change. Reject that order until the full transition can be committed.

SDK 1.5.7 `sp2_data_control_layer.cpp` lines 1142–1226 apply half the
party's current support share as a relative change to both approval
and stability. Prohibition reduces them and legalization increases them.
Apply single-precision arithmetic and cap each rating at one. A later
legalization does not undo the earlier loss. For example, a party with
25% support multiplies both ratings by 0.875 when prohibited and by 1.125
when legalized. An unchanged status has no further effect.

Apply the rating changes to the row that already includes language and
religion decisions. Process legalizations before prohibitions and then
by party ID, so a replacement opposition party can be admitted without
temporarily forcing single-party rule. This ordering is a local atomic
batch convention. The SDK iterates the received list. The remaining law
edits see the new ratings. A failed edit rolls back the entire batch,
including previous border effects and all public reports. A committed
change records the party ID, observed name key, event time and capital
position for Event_Log. The personal receipt stays in Mail.

## Border policy

The server processes a change in emigration first and immigration second,
before language, religion, party and law edits. Internal_Laws and a direct
DomesticAction use the same policy. The current saved flag determines
whether an order changes anything. A repeated value has no additional
effect. The command never overwrites the saved migration rates.

Each change compares the new flag to the corresponding flag of every
other country. A match adds five points to the bilateral relation and
a mismatch subtracts five. Clamp each step to the interval from −100 to
100. For example, starting at 99, a match followed by a mismatch ends
at 95. These immediate changes are separate from the longer-term
relationship target. They affect neither other pairs nor the peer's
domestic policies.

Closing emigration multiplies current stability by 0.95. Opening it
multiplies stability by 0.99. Immigration has no stability multiplier.
The calculation uses single precision. If the stability change would
require entering or leaving anarchy, reject the whole order until the
full government transition is available. Missing or ambiguous bilateral
data also rejects the order. A later rejected edit rolls back the
flags, relations, stability and political reports together.

See SDK 1.5.7 `sp2_politic_event_handler.cpp` lines 168–198,
`sp2_data_control_layer.cpp` lines 1229–1336 and 3275–3312 and
`sp2_data_control_layer.h` lines 322–325. The executable statements
use five relation points in both directions. The immigration comment
uses a different scale. The reference tests implement the statements.

## Treaty eligibility and annual charges

The [v7 reader](08_gss_save_format.md) normalizes the six condition words
before evaluation. Commands and module checkpoints already use the public
order. Reinterpreting an old checkpoint would corrupt conditions created
by the player. Start from BYOD to pick up corrected geography and terms.

The production adapter stores paired `cost_country_ids` and `country_costs`
vectors. Membership, pressure or suspension changes invalidate a treaty's
saved fees. An empty source list and a null invalidated list are distinct.
On the global budget wrap the IMF pass accounts for active agreements
before budget settlement. Annual aid paid is included in diplomacy expense
and aid received in IMF revenue. The three diagnostic columns split these
flows without adding them twice. Worlds without fee columns retain their
prior posting rules. See [accounting](../treasury_and_diplomacy.md).

## Treaty command safety (consent, succession, conflicts, rollback)

Diplomatic commands (`SP2DiplomaticAction` via `execute_diplomatic_action`, modules/sp2/systems/sp2_diplomacy.py) follow the SDK treaty lifecycle semantics of `GDataControlLayer::CreateNewTreaty`/`JoinTreaty`/`LeaveTreaty` (Server/Source/sp2_data_control_layer.cpp L3608-3970):

- **Voluntary participation** requires explicit acceptance for each invited
  country on either side. Pending members cannot grant access, supply
  research or bypass mandatory eligibility checks. The creation dialog
  starts private, with only the player on A unless requesting aid.
  Anarchy blocks creation.
- **Treaty Details** uses the same admission checks as the server for
  current conditions, outstanding consent, war and stored eligibility.
  An absent eligibility list permits a read-only projection from the
  current world. An explicitly empty list admits nobody. A country
  meeting the conditions still needs an invitation for a private agreement.
  Reject remains available if the invited country becomes ineligible.
- **Voluntary withdrawal** uses `frmModify/btnModify` for active members
  and `frmModify/btnRefuse` for suspended members. Leaving removes the
  country's current membership and preserves the original signatories.
  Later eligibility reviews cannot reinstate a withdrawn member.
  A unilateral target cannot leave this way. See
  `sp2_treaties_detailed_window.cpp` lines 1000–1169 and
  `sp2_data_control_layer.cpp` lines 3892–3925. Mapping a suspended
  member to the inactive refusal control is a module interpretation.
  The SDK header does not expose the body of `GTreaty::SuspendCountry`.
- **Economic aid** from the globe puts the player on B and invites the
  foreign donor on A. Creating an offer from the editor reverses those
  roles. Both sides need active members before settlement. Opposite
  directions can coexist and only original recipients can enter B.
  Managed responses to player proposals are separate from autonomous
  proposal generation. See the [decision and accounting rules](../history/treasury_and_diplomacy.md#voluntary-economic-aid).
- **Alliance** invitations and membership use only side A. Creation
  requires an invited partner and the RelationsNotAtWar condition
  (`sp2_data_control_layer.cpp` lines 3624–3628). The foreign controller
  checks each active or invited partner separately, excluding suspensions.
  Below 60 minus 40 times pressure for any partner, it declines. Missing
  observations keep consent pending. See `sp2_ai.cpp` lines 2533–2575.
  Managed countries may [join or propose alliances](06_ai_and_events.md#foreign-alliances)
  on the membership clock. Active membership grants passage and factors
  into a separate [defense decision](06_ai_and_events.md#defensive-participation).
- **Military access** requires one member per side (SDK 1.5.7
  `sp2_treaties_detailed_window.cpp` lines 340–348 and 798–808).
  Quick Treaty places the requester on B. The agreement grants reciprocal
  movement after consent. A third country may never join. For a player
  on side B, Mail opens Treaty Details without changing membership.
  The [native invitation check](../history/free_play_readiness.md#verification-boundaries)
  covers consent and refusal from a staged save with both outcomes
  verified after reloading. Managed foreign
  governments review recorded player invitations on either side following
  `sp2_ai.cpp` lines 2577–2635. New invitations require relations of at
  least 40 minus 30 times bilateral pressure. A third country with relations
  above 40 to the responder and below −80 to the other party prevents
  acceptance. Insufficient observations leave the decision pending.
  War blocks acceptance. No new autonomous proposal type is enabled.
  See [movement rules](05_military_and_covert.md).
- **Assume foreign debt** is a one-time offer to pay the negative treasury
  balances of the countries on B. All parties must consent. A withdrawal
  cancels the proposal so other payers never inherit the departing share.
  [Settlement and evidence](../history/treasury_and_diplomacy.md#foreign-debt-assumption-evidence)
  describe the conditions, the reaction of managed countries and the limits
  of the inferred one-time classification.
- **Military withdrawal** requests a [single authorized return](#military-withdrawal).
  A pending offer accrues the existing pressure loss until resolved.
- **Embargoes** bind their targets immediately. Other imposing countries
  on A must still accept. A targeted B country cannot leave or terminate
  the embargo. The opposite direction can coexist. See
  `sp2_data_control_layer.cpp` lines 3708–3724, 3782 and 3915.
  Active weapon embargoes block the seller-to-buyer direction in the used
  unit list and settlement. An economic embargo does not block this sale.
  Active economic embargoes block A selling commodities to B in both
  [market passes](03_economy_and_budget.md#market-access-and-available-supply).
  Foreign management [reviews invitations on A](06_ai_and_events.md#replies-to-joint-embargoes)
  only for recorded player proposals. Refusal leaves the existing
  seller restrictions intact. The target receives no invitation.
- **Administrator succession**: the administrator is derived from current membership (first active Side A member, else first Side B member, `treaty_administrator`). `terminate_treaty`/`suspend_member` require the administrator; when the incumbent leaves or is suspended the next member inherits authority, so a treaty never loses its administrator while members remain.
- **Duplicates and conflicts**: an identical live treaty (same type and member set, invited or accepted) is rejected as `Duplicate treaty command`; duplicate joins and non-member operations are rejected. Batch commands resolve deterministically in queue order and each command is individually atomic.
- **Transactional integrity**: every command runs under `@atomic` (modules/sp2/transactions.py). Rejected commands and injected persistence failures restore tables, globals and table revisions; a multi-actor batch keeps committed commands and fully rolls back the failing one. Pending invitations persist through save/load via the `side_b_pending` treaty column.
- **Verification**: tests/test_sp2_diplomacy.py covers consent flows, parameterized rejection probes (state-unchanged incl. revisions), succession, deterministic conflicts, schema-registry fault injection and save/load of pending state. Autonomous diplomacy remains disabled.

## Managed trade responses

At the start of each full day, consider live proposals from the player
in ledger order. Check the recipient's active foreign controller grant
before applying the 32-offer limit. An unmanaged or inactive country
cannot consume the review slots belonging to other countries. Leave its
offers pending under the usual withdrawal and expiry rules. Submit each
answer as the recipient, using the current settlement state after any
earlier deals. Keep the existing response history bound of 128 entries.

## Technology trade

TradeAction carries optional give_technologies and request_technologies.
Each entry is an integer triple of branch (1–4), characteristic (0–11)
and level (1–10). A side may name each track once. Older ledger rows
without either list represent empty terms. Responses identify the offer
and cannot replace its terms.

At proposal and again on acceptance, read both countries' research
maxima from the same snapshot. A level must exceed the recipient's
floored maximum and stay within the supplier's floored maximum.
Reject missing or ambiguous research data. Change only the recipient's
specified maxima. Keep the supplier's research, funding and expenses
intact. Commit both directions, regional transfers and the net cash
payment in one transaction. A stale proposal can still be declined
or withdrawn. See SDK 1.5.7 Server/Source/sp2_economic_event_handler.cpp
lines 204–228 and 275–295 and Client/Source/sp2_trade_detailed_window.cpp
lines 1140–1235.

The SDK declares GetTechValues in sp2_data_access_layer.h but does
not supply its implementation. The selector and managed recipient
comparison use the target level's c_fTechnologieCost reference from
includes/common_lib/sp2_constants.h lines 328–339 as an estimate.
It never debits an account. The original adjustment for the recipient's
existing knowledge is unverified.

## Regional trade

TradeAction allows a proposal to name give_regions and request_regions
alongside the existing cash terms. The first territorial offer extends
the ledger with two lists of Int64 IDs. Existing cash rows get empty
lists. Only the stored offer ID accompanies a response. An acceptance
requires the recipient's authority and the same verification as the
proposal. Rejection and withdrawal remain possible after a region
changes hands. No response to an expired or settled offer is valid.

Use the political owner to determine which regions can be offered.
Validate distinct IDs, both parties' current holdings, live population
and resource data, pending annexations and active battles. Prevent a
party from giving away its last unclaimed territory without receiving one.
Use the SDK RegionValue calculation on the current snapshot. Multiply
the sum of the 27 regional resource outputs by 1,000. A missing, negative
or nonfinite production input invalidates the quote. See SDK 1.5.7
Server/Source/sp2_data_access_layer.cpp lines 3577–3588 and
includes/common_lib/sp2_constants.h line 854.

Settle the whole transaction under execute_economy's rollback boundary.
Transfer military control only where the outgoing political owner also
holds military control. Then transfer political ownership and rebuild
national demographic, resource and geographic totals using the shared
transfer path. Keep original borders and any third-party occupation.
When the military step temporarily removes a country's final capital,
resolve a capital from its new controlled holdings. Only the net cash
leg posts to the treasuries. See sp2_economic_event_handler.cpp lines
231–270.

For managed recipients, compare both packages including current regional
prices. Require a strict advantage, sufficient net funds and requested
cash plus annual debt service within the SDK limit of 90% of revenues.
The strict comparison approximates EvaluateTrade. Its exact fairness
bands are unavailable. See sp2_ai.cpp lines 3651–3676. The installed
exchange replay starts with a controlled proposal. Automated origination
of a buyback is separate from responding to a player.

### Occupied territory buyback

SDK 1.5.7 Server/Source/sp2_trade_ins.cpp lines 13–87 select the first
politically owned region under different military control. The proposer
offers ten times RegionValue to its occupier. The code submits the offer
only when the resulting treasury would be negative and the absolute
value of ten percent of that balance is below budget revenues.

This is not a valid political transfer. In sp2_economic_event_handler.cpp
lines 231–270 the money moves first and military control changes only
where the two owners already agree. Requesting political control for its
existing owner succeeds without a control change in sp2_data_access_layer.cpp
lines 1396–1398. Do not send this offer through ordinary regional trade.
The Free Region treaty is a separate route for relinquishing occupation.
Evidence of a distinct buyback settlement or an explicit correction to the
reference behavior is still needed.

## Regional annexation

Quick Treaty opens the existing treaty editor for type 18. The player
must militarily control regions of the chosen foreign political owner.
The server checks the exact sorted list again at confirmation. Cancel
has no effect. A pending region keeps its first clock. A declaration
cannot include active battles or exhaust the owner's political territory.
See SDK 1.5.7 `sp2_background_earth.cpp` lines 3927–3944, 7983–7987 and
8707–8727 and `sp2_treaties_detailed_window.cpp` lines 578–585, 790–798
and 1426–1434. The unilateral declaration is an inference from the editor
and control flow. Only a declaration of `SideBCanLeave` is available in
`sp2_treaty.h` line 248. No acceptance by the owner is simulated.

The declaration charges the observer penalty once. Each other active
country needs both bilateral observations. In single precision subtract
its relation to the owner from its relation to the holder after adding
100 to both. Subtract 10 and a further 15 for an ally of the owner.
Apply only negative values to its relation with the holder, floored at
−100. Missing observations reject the entire order.

Store the displayed minute (including pending time) and a deadline
180 days later for each region. Process due claims in region ID order
on the first committed diplomacy pass strictly after the deadline.
Active combat delays settlement. Losing control, including by liberation,
cancels the claim. A recovered region needs a fresh order. Recheck both
owners and protect the final territory even when multiple claims fall due.
Retain the latest outcome per region for notices and checkpoint reload.
See `sp2_constants.h` lines 787–789, 851 and 1016 and
`sp2_data_control_layer.cpp` lines 64–85, 302–343, 423–478, 4029–4060
and 4835–4858.

Transfer political ownership and preserve original ownership. Recompute
capital, area, age, language and religion totals, controlled supply and
all 27 demands. Refresh orders without rewriting settled trade or cash.
The sandbox moves at most the previous owner's remaining reserve, capped
at the truncated 75% of the region's working-age cohort. This conserves
the two pools and preserves enlisted forces. The SDK writes the previous
owner twice in `sp2_data_access_layer.cpp` lines 1384–1421, specifically
1410–1412. The intended recipient remains an interpretation.

See [GSS import](08_gss_save_format.md), `tests/test_annexation.py` and
`tests/production_annexation.py`.

## Region liberation

SDK 1.5.7 `sp2_background_earth.cpp` lines 3924–3952, 8039–8043,
8128–8137 and 8707–8727 distinguish offering to return control from
asking for it. Treaty type 19 has exactly one military controller on A
and one political owner on B. Either may initiate the private offer.
The existing editor does not swap these sides.

The server binds the sorted list of all matching region IDs to the
invitation and saves it with the checkpoint. It rechecks the list before
acceptance. Any active battle in those regions or a change in holdings
blocks the entire transfer. This is a sandbox safeguard. Refusal or
cancellation removes the invitation without moving troops, ending a war,
changing borders or granting access. The previous ID cannot be reused.

With foreign management enabled, the invited owner accepts. The controller
declines below −40 minus ten times the pressure ratio and accepts above
80 minus forty times the ratio. Between these thresholds it declines
when its combined allied unit value exceeds the owner's. Missing strength
data leaves that comparison pending. See `sp2_ai.cpp` lines 2701–2775.

On acceptance the server restores military control in ascending region
order. The MultiMOD branch in `sp2_data_control_layer.cpp` lines 4061–4096
adds two points to the returning controller's observed bilateral relations
per region, capped at 100. It adds five absolute units to the political
owner's stability once. Lines 3275–3289 clamp this to 1.0 on the normalized
scale. This variant can therefore give a large reward even for a small
return. Government transitions remain outside the agreement.

Captures and returns use the same control update (lines 200–291, 359–421).
Manual state orders scale by one minus or plus each region's share of the
national population using single-precision ratios. Automatic and private
orders reflect net supply or demand. Controlled production, population,
tourism, GDP, projected income tax and market shares refresh without
advancing the economy clock or settling cash. Capital recovery chooses
the largest city in the first recovered region or its encoded region ID.
See [technical debt](../technical_debt.md) for relocation and annexation
limits. Reproduce the two directions in `tests/production_liberation.py`.

## Military withdrawal

SDK 1.5.7 `sp2_background_earth.cpp` lines 3939 and 8071–8075 and
`sp2_treaties_detailed_window.cpp` lines 790–798 put the requester on A
and the visiting country on B. The editor also lists this type at line
1836. This module requires one country on each side because the server
uses one ID per side. No country gains command of the other country's
units. Withdrawal and transit permission remain distinct agreements.

The active module models an invitation, based on the side B decision
in `sp2_ai.cpp` lines 3134–3166 and the pending relation loss in
`sp2_world_behavior.cpp` lines 2948–2956. The implementations of
`SideBCanLeave`, `Ponctual` and `ShouldBeActive` remain unavailable.
The invitation is private. The sponsor may withdraw it and the visitor
may refuse. Acceptance, refusal and cancellation retire its ID.

When foreign management is enabled, a recorded player invitation reaches
the visitor's authorized controller. Relations above −40 favor withdrawal.
At or below −40, the ratio of visitor strength to requester strength must
be strictly below a threshold rising linearly from 0.5 at −40 to 1 at
−100. If the requester has no strength, the ratio defaults to 10 for a
positive visitor and 1 for two zero values. Missing prices leave a
strength-dependent decision pending. The module estimates each side from
observed unit costs and quantities for the country and its distinct
active allies. The exact SDK allied weighting remains unknown.

`sp2_data_control_layer.cpp` lines 3996–4027 and `sp2_unit_mover.cpp`
lines 2454–2539 establish the direction of movement. The server checks
military control and live group positions at acceptance. It cancels an
inbound route while the visitor is still outside. A visitor inside receives
a timed route to the nearest reachable region under its own or allied
military control, excluding the host. Region distance uses the first map
vertex as an approximation of RegionLocation. City selection, readiness,
travel time and compatible merges use existing movement rules. The exit
cannot re-enter the host or seize territory. A change of control can stop
the route. Unrelated stationary groups stay put. The SDK loop has an
ambiguous fall-through for stationary groups outside the host.

Orders and the bounded +10 relation effect for observed partners of A
commit together. The SDK's modified server branch applies that effect.
An impossible route, unsupported roster or active battle blocks the
whole settlement. A managed visitor declines after an unsuccessful
attempt. When land routes fail, a guest at peace can use a
[timed crossing](05_military_and_covert.md#peaceful-crossings).
A guest at war requires [naval support](05_military_and_covert.md#wartime-crossings)
at the resolved destination.
The order grants no access treaty and creates no fleet.
The one-time effect does not permanently ban future visits.

Reproduce the arranged visit in `tests/production_withdrawal.py`.
For a separate native run, enable `OPENPOWER_NATIVE_MOVEMENT_ONLY`,
`OPENPOWER_NATIVE_MENUS_ONLY`, `OPENPOWER_NATIVE_WITHDRAWAL` and
`OPENPOWER_SP2_FOREIGN_MANAGEMENT` with value `1` at 1280×720.
The server-side fixture builds an isolated checkpoint from the installed
opening world and brings group 1294 into region 1854 under reciprocal
access before player selection. The client receives a paused checkpoint.

## Discrete diplomatic events

Two documented discrete relationship mechanics are integrated into `SP2DiplomacySystem.update` (modules/sp2/systems/sp2_diplomacy.py), both duplicate-safe across ticks and save/load:

- **Pressure relation loss** — `IterateLossRelationsFromPressure` (Server/Source/sp2_world_behavior.cpp L2891-2970), called inside the 2.0-day news iteration (L1925) before `IterateTreatiesSuspension`. `compute_pressure_relation_losses` penalizes each pressure member against every original member that has not yet accepted by `c_fRelationLossAnnualyFromPressure` (15/yr, sp2_constants.h L756); a pending `RequestMilitaryPresenceRemoval` treaty without pressure members penalizes its two original sides by `c_fRelationLossAnnualyFromMilitaryRemoval` (50/yr, L757). Losses scale with elapsed 2.0-day periods tracked by the persisted `last_pressure_loss_day`, so a period never double-applies. **Reference observability**: all eight captures carry zero pressure members and zero type-16 treaties (verified by byte-level inspection of the serialized `m_vPressure`/originals sets), so this pass has no measurable effect on the reference set; it is implemented faithfully and covered by synthetic tests.
- **Government-change relation delta** — SDK `ChangeGovernmentType` (Server/Source/sp2_data_control_layer.cpp lines 630–637) subtracts the old government-pair modifier from the new one for each other active country. The module tracks transitions with a persistent `gvt_type_snapshot`. The sparse `GVT_TYPE_RELATIONS` table is a local approximation. Comparing two saves does not establish the missing pairs or validate a zero default. Keep player government changes and election overrides unavailable pending independent evidence and an atomic transition covering leadership and party status. See [technical debt](../technical_debt.md).
- **Mandatory participation restriction** — an invitation cannot bypass `CountryCanJoinThoseConditions` `RelationsNotAtWar` (sp2_data_control_layer.cpp L4656-4668): a country at war with a member cannot be invited (`At war with target`) or join/accept (`At war with member`). Punctual war treaties are exempt (L4821).
- **Decoder fidelity** — `treaty_save_decoder` retains `side_a_originals`, `side_b_originals`, `pressure_members`, `side_a_suspended`, `side_b_suspended`, `conditions`, and `eligible_countries`; `country_save_decoder` exposes `military_rank` and `military_strength`.
- **Treaty conditions & deterministic reevaluation** — `modules/sp2/treaty_conditions.py` decodes and evaluates all 6 SDK `ETreatyConditions` categories (`GeographicProximity` via continent/geo_group, `MilitaryStrengthSimilitude` Top10/25/50/100, `EconomicStrengthSimilitude` Top10/25/50/100, `PoliticalSimilitude` 7 government groups, `ResearchLevelSimilitude` 0.25/0.50/0.75, and `RelationsNotAtWar`). `iterate_treaty_suspensions` deterministically recomputes `eligible_countries` from `conditions` and suspends/reactivates members on Side A and (when `side_b_can_leave`) Side B, surviving save/load.
- **Differential comparison reconciliation** — `scratch/discrete_event_relation_before_after.csv` (`dir=0.0`, day-344 `abs=84,251.86`, `med=4.705`) was confirmed bit-for-bit identical to a no-op baseline (`predicted == initial`) caused by omitting `history_modifier` from raw `.gss` imports (so `refresh_targets` skipped convergence), whereas BYOD-backed runs with `history_modifier` produce the active convergence metrics documented in [Treasury and relationship investigation](../treasury_and_diplomacy.md).
- **Verification**: tests/test_sp2_diplomacy.py and tests/test_sp2_diplomatic_pilot.py cover all 6 condition categories, consent-cannot-bypass-eligibility, deterministic reevaluation and save/load continuation, dynamic `military_rank` recomputation driving treaty suspension, simultaneous government-change sequential deltas, epoch-seeded pressure cadence, war-participant rejection, differential comparison input guards, and bounded opt-in diplomatic AI (`modules/sp2/diplomatic_pilot.py`). Autonomous diplomacy remains disabled by default and requires explicit controller grants and restricted treaty allowlists.

## Controller lifecycle and no-action diagnostics

A full-world autonomous run plateaued: day 730 recorded 3,648 reviews / 1,509 accepted commands and day 1,826 only 7,537 / 1,512, with active treaties constant at 367 and pending proposals at 123 → 122. Structured no-action diagnostics (`state.globals["sp2_diplomatic_review_diagnostics"]`, string-keyed integer counters, plus per-controller `last_skip`) attribute every silent review pass to one measurable cause:

- `skipped_budget_exhausted` — the controller's accepted-action budget is spent and its idle window has not elapsed.
- `skipped_inactive_country` — the controlled country deactivated.
- `no_choice` / `blocked_*` — reviews ran but no candidate survived cooldown, inertia, allowlist, or fiscal/political safeguards, or candidate generation found no viable pair (historical pair memory excludes every partner previously proposed, invited, or declined for a treaty type; the inertia floor rejects proposals whose objective score implies no gain; treaty conditions filter partners).
- `choice_queued`, `accepted`, `rejected`, `budget_refreshed` — activity accounting.

**Demonstrated defect and correction**: `max_actions` originally acted as a permanent lifetime budget — once spent, the controller stopped reviewing forever and could never answer a material change (economic collapse, relationship deterioration, war). The budget now bounds activity *bursts*: after one full idle `cooldown_days` window without an accepted action the budget refreshes (`budget_refreshed`), so saturated controllers return to equilibrium participation. No new policy coefficient was introduced; the refresh horizon reuses the existing `cooldown_days` safeguard. Legacy saves without `last_accepted_minute` refresh once on first review.

**Legitimate equilibrium**: high-relation worlds exhaust viable candidates (inertia floor plus condition filters) and stay silent until conditions change; controlled tests confirm controllers then adapt (relationship collapse below the withdrawal floor queues `withdraw_deteriorated_treaty`; refreshed budgets withdraw a second deteriorated treaty). Pending invitations follow SDK lifecycle semantics — invited members remain pending until acceptance or decline, with no expiry — so a saturated invitee neither drains nor expires an invitation; once its budget refreshes the invitee resolves it explicitly (tests/test_sp2_diplomatic_pilot.py: equilibrium plateau + adaptation, budget refresh lifecycle, pending-invitation lifecycle).
