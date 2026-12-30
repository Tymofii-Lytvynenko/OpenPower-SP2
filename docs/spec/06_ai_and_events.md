**Latest validation** [Treasury and relationship investigation](../treasury_and_diplomacy.md), [Extended campaign evidence](../extended_reference.md), and [Port parity audit](../port_parity_audit.md) record current day-344 fidelity metrics and AI/controller scope. Foreign management is enabled by default in new interactive Free Play games, with a manual opt-out; use `sp2.simulation.advance` for partition-independent progression. See [development partnerships](#development-partnerships) for limited cooperative initiatives.

# Controller integration and event boundaries

## Restoring scheduled turns

The session restores `sp2_scheduled_countries` from the checkpoint as
an ordered list of country and time pairs. JSON arrays become tuples
before the first paused snapshot. This preserves duplicate turns and
fractional days without dispatching anything. A missing field stays
absent in older saves. Malformed pairs fail at load. Compare immediately
after restore because the next scheduler pass replaces the list.

## Foreign research missions

The optional foreign administrations use the current country schedule
after cell timers advance. The host checks the player grant and each
foreign controller's live authorization. An administration can wake
dormant home cells and execute fully recorded ready missions. A missing
record never implies a default mission. In-flight timers can still
expire with management suspended. No new order runs until a later
authorized turn. Government replacement remains unavailable.

SDK 1.5.7 references are `sp2_ai.cpp` lines 175–199 and 3602–3653,
`sp2_covert_actions_ehe.cpp` lines 141–201, `sp2_covert_actions_ehe.h`
line 8 and `sp2_constants.h` line 785. Relations must be strictly below
−60. The SDK scan appears intended to select the lowest relation but
does not update its minimum. We follow the observable loop semantics
and take the highest eligible active country ID regardless of table
order. The medium, unspecified military research mission requires
at least 15% modeled success for a recruit. Actual resolution uses
the selected cell's training and the existing branch draw.

The initiative policy is local. A country considers one assignment at
a time when it has complete research records and can gain a whole
level in at least one eligible field. An active cell already present
takes precedence over the first other active cell in roster order.
After transit the next country turn rechecks the opportunity before
paying the ordinary preparation fee. The existing treasury rules
allow debt. A prepared mission retains its recorded assignment.
The system's checkpointed random stream rolls back on rejected
resolution. Player orders retain their own stream and private reports.

The SDK planner's selection frequency, dormant cells abroad, automatic
recruitment and other initiatives remain open. See the
[continuation checks](../history/free_play_readiness.md#foreign-research-missions).

## Replies to player partnerships

With foreign management enabled, seven partnership types use the player
proposal list, controller grant, treaty conditions and hostility checks.
The experimental pilot's 24-agreement limit includes inherited memberships
and does not govern these replies. Foreign-initiated development projects
retain the separate sponsorship policy below.
An imported pending row alone grants no authority. The server issues a
join or refusal through the normal treaty command and records one reply.
Missing required observations leave the proposal pending. A pair with
multiple rows in either direction supplies no reliable relationship.
The server selects bilateral observations involving a recipient or the
player before building the response contexts. At the 32-command limit
it retains only unresolved proposals. Player advisers remain disabled.

Mail and the Event Log read the committed reply. When available, the
agreement name and reason are retained even if the row is later removed.
Older history entries have neither field. The SDK reference is
`Client/Source/sp2_data_control_layer.cpp`, ShowTreatyRefusal, lines 1300–1350.
This implementation retains the existing per-country messages.

SDK 1.5.7 `Server/Source/sp2_ai.cpp` supplies the additional decision rules.

- Lines 2857–2898 require a balanced budget or better for Noble Cause.
  Unless pressure exceeds one half, a relationship above 40 with any
  active country outside the proposed membership blocks acceptance.
- Lines 2900–2919 require a surplus for a new cultural exchange unless
  pressure exceeds one half.
- Lines 2923–3008 evaluate economic partnerships and human development
  collaborations by relations alone after the common checks. The mean
  with other side A members must exceed −40 minus 20 times pressure.
  No individual score may fall below −80. Both rules include pending
  partners and apply to older bilateral side B recipients.
- Lines 3236–3309 require a common market to add a partner and meet
  the pressure-adjusted mean relationship threshold. Projected expenses
  divided by revenue plus one may reach 1.25.
- Lines 3312–3380 require a higher-ranked research partner. The minimum
  fraction depends on the research condition and relations. The relationship
  score uses all partners in the numerator and the count of higher-ranked
  partners in the denominator. The 1.1 expense ratio cap is waived in war.
  Eligibility and hostility checks still apply.
- Lines 3385–3416 restrict weapon trade to side A. Economic ranks 1–39
  require a private offer. Expenses divided by revenue plus one must
  be at most one. Every partner must meet the threshold of 60 minus
  20 times pressure. See `includes/common_lib/sp2_constants.h` lines
  780–786 for the four relation thresholds. An active agreement can
  open procurement under `sp2_data_control_layer.cpp` lines 7867–7888.
  War, embargoes, suspensions and producer policy still restrict orders.

These rules evaluate an invitation before membership. A pending invitee
has no current charge under `sp2_data_control_layer.cpp` lines 6894–6948.
Active membership uses the treaty finance ledger at settlement. Projecting
the future cost of a new development sponsorship is a separate safeguard.
The checks cover fresh player offers. Automatic reviews of existing
memberships and autonomous creation of weapon trade agreements remain open.

## Replies to joint embargoes

A recorded player proposal can bind a target immediately and still have
outstanding invitations on the imposing side. Only those invitees receive
a review. A verified foreign controller issues a normal join or refusal
and writes a single result to Mail through the same atomic command as
other partnerships. A refusal preserves the restrictions already in force.
The daily cap of 32 responses applies across all invitation types. An
imported agreement alone does not grant permission to act.

SDK 1.5.7 `Server/Source/sp2_ai.cpp` lines 3418–3518 and
`includes/common_lib/sp2_constants.h` line 784 distinguish the two policies.

- For an economic embargo, relations with **each target** must be at most
  −40. Resource coverage must be at least 0.8. The country uses the same
  observed sector inputs as economic partnership proposals. Relations with
  **each other imposing participant** must exceed −40 plus 20 times
  pressure. An opposing coalition with greater unit value blocks entry.
  Each side counts its active direct allies once, including an ally
  shared by several participants. Equal totals permit entry.
- For a weapon trade embargo, expenses must not exceed revenues plus one.
  The SDK handler tests the imposing side A. Relations with each other
  participant there must be at most −40 plus 20 times pressure. This
  counterintuitive side choice follows the handler. The module excludes
  the respondent itself and counts other outstanding invitees. Neither
  the self-pair nor the membership interpretation has independent
  save-pair confirmation.

Missing required observations defer the answer. An incomplete price list
cannot establish relative military strength. The resource projection
rejects missing, duplicate, negative and non-finite sector inputs.
The two policies only answer player invitations and do not initiate
new embargoes. See [installed-world evidence](../history/free_play_readiness.md#joint-embargoes).

## Development partnerships

Only a newly authorized foreign roster starts this policy. The first review
runs at the start of the first complete simulation day, after outstanding
player proposals. Later reviews use the diplomatic profile's 90-day cooldown.
The host stores the next review minute. Pausing, saving, partitioning time
or toggling management cannot grant a second turn. Older checkpoints with
no cursor keep their current behavior until management is enabled again.

SDK 1.5.7 `sp2_join_friendly_treaty.cpp` lines 219–235 and 307–332 and
`sp2_constants.h` line 782 support development as an objective for a country
with a human development factor below 0.5 and relations above 20 with
potential partners. The existing SP2 policy favors a higher development
index. It requires a strictly positive gap because equal levels yield no
bonus. Countries in anarchy, hostile pairs and missing observations do not
qualify. Sponsors also face the fiscal and political safeguards in
`diplomatic_pilot.py`.

A first five-year run permitted 107 agreements and left 64 foreign
countries with an unfunded basic service. The production policy now asks
whether each automated party could cover its share of the annual dues
from projected revenue after expenses. It uses the settlement weights in
`treaty_finance.py`. A deficit, missing cost data or an unknown spending
basis blocks the automated decision. A human still chooses freely and
sees their projected share in the existing treaty description. The
affordability test is a game policy introduced in OpenPower. It
does not guarantee solvency if revenues fall after signing.

Free Play currently chooses a single partner per offer. The policy scores
the observed relationship, development gap and sponsor's welfare need.
The highest-scoring compatible offers go first, then country ID breaks
ties. A country participates in at most one new pairing per review. One
live bilateral sponsorship or pending invitation blocks additional
sponsorship. Original signatories prevent another approach to a pair
after refusal. The bilateral limit excludes shared membership in large
organizations such as the WHO. These limits and review timing are OpenPower
choices. The SDK also considers joining existing organizations, collective
invitations and other objectives. Those choices remain open.

Both countries enter side A through separate server commands. A foreign
recipient uses the existing cooperative response policy and its own grant.
A failed responder command rolls back creation. For a human recipient the
pending proposal stays in Mail until the player acts in Treaty Details.
Only an active collaboration contributes to the human development bonus.
No AI proposal enters the player-issued request queue.

## Annual capacity for partnerships

The development review, public entry and economic proposals all use
`proposal_budgets`. A country can commit to more than one kind of
agreement before the next budget calculation. For each decision the
server computes current active dues and outgoing aid using the same
ledger as settlement. It uses the greater of this amount and the
last diplomatic expense in the budget. This prevents counting active
dues twice and spending expected savings before settlement.

A pending bilateral development or economic offer reserves the
sponsor's prospective annual share only. This applies to a single
active sponsor and one invited partner on side A with no pressure or
suspensions. The player can inspect the estimate in the description
field of Treaty Details. Refusal releases the reservation. Acceptance
moves the share into the active calculation. The planner reads the
treaty roster on each review, including after restore. No reservation
changes treasury cash, books an expense, creates an extra save field
or answers an invitation.

These safeguards apply to voluntary foreign initiatives. Player
decisions and the separate SDK response rules retain their own checks.
The estimate uses today's economic strength. The eventual settlement
can differ if the weights change. See the [comparison with settlement](../history/free_play_readiness.md#incoming-economic-offers).

## Reviewing current memberships

Enabled foreign administrations reconsider existing alliances, common
markets, economic partnerships, human development collaborations and
economic aid commitments before voluntary entry on the same 90-day
membership clock. The original
schedule is unknown. SDK 1.5.7 `sp2_ai.cpp` lines 60–88, 375–404 and
2464–2532 call the type-specific response again for current members and
stop after one withdrawal. OpenPower orders treaties and then countries
by ascending ID. After each exit the next country evaluates the remaining
roster. An actor that leaves cannot initiate another entry or sponsorship
in this membership review. Pending invitees and involuntary sides remain
outside the review. A signed aid donor can withdraw while another donor
is deciding.
An imported active treaty can be reviewed before a local invitation has
added pending lists to the table.

| Agreement | Reason to leave | SDK lines |
| --- | --- | --- |
| Alliance | A nonsuspended partner has an observed relation strictly below −20. Pressure and the admission threshold do not apply. | 2533–2576 |
| Common market | The mean relation with the other members falls strictly below −20. Current members do not repeat admission cost and overlap checks. | 3236–3309 |
| Economic partnership or human development collaboration | One relation falls below −80 or the mean is at most −40 minus 20 times the pressure ratio. | 2923–3007 |
| Economic aid | A donor checks the recipients' ranks, a mean relationship strictly below −20 and the affordability of its aid share plus current dues. Recipients retain their place. | 3171–3233 |

The relation averages use the module's existing REAL32 accumulation in
country ID order. Incomplete, duplicated or invalid observations cannot
supply a missing score. A suspended country can relinquish its membership.
The planner projects each accepted departure onto the remaining roster
before considering the next member. The server validates the ordered
`leave_treaty` actions again, including each country grant, unique actor,
active agreement and the member's role. Aid withdrawal requires an
active or suspended donor. The other types require settled one-sided
memberships.
The batch shares the manual command's membership removal and fee
invalidation. It publishes one treaty table and retains one notice per
affected player agreement and departing country. Logging and all
withdrawals in the batch commit together. A failure on a later notice
cannot leave an earlier exit behind. The batch has no client command.
Player advisers remain disabled.

For 16 or more scores the mean uses an ordered REAL32 accumulation.
The scalar path is cheaper on short lists. Both paths round each input,
each addition and the final quotient to single precision. The divisor
may differ from the number of partners for research agreements.

Pressure membership initiatives, review of outstanding invitations by
incumbents and withdrawal rules for other treaty types remain separate
work. Retention of inactive rows follows the current treaty handler.

## Joining public partnerships

A new managed roster first considers existing common markets, economic
partnerships and research partnerships after 90 complete days, then every 90 days. The server
keeps `sp2_next_membership_review` in the save. A legacy world without
this cursor receives no voluntary entries until management is enabled
again. The player is never a candidate.

SDK 1.5.7 `sp2_join_friendly_treaty.cpp` lines 24–55 and 137–167
distinguish voluntary entry from a reply to an invitation. A better
economic rank than the mean member rank suffices for the preference
check. Otherwise mean relations must exceed −20 for a common market
or 40 for economic and research partnerships. Equal rank uses the relations test. The server
rechecks war status, the authorized principal, conditions, eligibility
and consent through the normal side A join command.

OpenPower limits this policy to settled, public, one-sided agreements
with an explicit eligibility list, at least two active members and no
pressure or suspensions. Until an eligibility list exists, voluntary
entry is closed but unrelated bilateral proposals remain possible. Active, suspended or invited countries avoid
overlapping agreements of the same kind. Former original signatories
do not automatically rejoin their old agreement. Countries need known
relations with all members, nonnegative cash and a surplus covering
their projected dues under the settlement weights. These are safeguards,
not a prediction of future solvency. A review ranks choices by descending
mean relations and then ascending treaty and country IDs. At most one
entrant per agreement and one admission per government keep fee quotes
consistent within the review. This ordering, cadence and spending policy
are local choices. They do not reproduce the SDK's planning frequency.

## Foreign aid initiatives

A foreign administration can request economic aid on the existing 90-day
membership review when its annual expenses reach or exceed receipts.
SDK 1.5.7 `sp2_economic_aid.cpp` lines 30–42 and `sp2_ai.cpp` lines
2333–2365 describe a recipient seeking its friends with a surplus. OpenPower
uses the SDK's relationship threshold above 60 and counts active,
pending and suspended recipient agreements against a limit of four.

The review considers the widest deficits first. It checks the rank,
observed relationship and current grants for each party. A request can
include several donors. It considers the strongest friendships first to
keep hostile donors apart and falls back to one donor if the joint quote
fails. The review reserves every invited donor. Active, suspended and
pending donations already reserve their donors. A duplicate relationship
is ambiguous. Previous original signatories cannot repeat an initiative,
and an outstanding invitation keeps the recipient out of a new one.

After reviewing requests, a managed donor can offer aid to a country
with a deficit and a relationship above 20. The donor considers the
lowest economic standing first, using the highest numerical economic
rank. See SDK 1.5.7 `sp2_economic_aid.cpp` lines 13–22 for the
initiative, `sp2_ai.cpp` lines 2324–2348 for target selection and
`includes/common_lib/sp2_constants.h` lines 780–786 for the threshold.
The deficit requirement, request priority and reservation for each
successful donation are OpenPower policy.

The forecast uses current non-treaty expenses, estimated treaty fees and
the contribution formula used at budget settlement. It requires that the
incoming aid exceed the recipient's dues and that the donor's annual
surplus cover both the donation and dues. If a human donor can still
decide, the review prices the roster both with that seat pending and
with it active. A pending member counts toward the total dues and pays
nothing. Consenting donors divide the aid using the settlement formula.
These safeguards and the fallback order are OpenPower policy.

The initiator registers on side B when requesting aid and on side A when
offering aid. Each managed invitee can accept through its own command
grant. Creation and the managed responses share a transaction. A failed
response rolls back the proposal and any earlier responses in that
transaction. A player invitee answers through Treaty Details from Mail
as either donor or recipient. Aid settles after both sides have active
members. A player waiting or declining leaves an already active transfer
between consenting countries in effect.

At a [membership review](#reviewing-current-memberships), the SDK
affordability test adds the aid quote and current treaty dues to the
donor's projected expenses. The quote uses the enrolled recipients and
donor count. The actual settlement uses active members. If a donor exits,
the next decision sees the revised donor count and recomputed dues.
The budget then reallocates the transfer among remaining active donors.
The last active donor's exit leaves the agreement inactive and preserves
the recipient and any unanswered invitations.

## Foreign alliances

On the same 90-day membership clock, a foreign administration considers
public entry before sponsorship. The player can receive an invitation.
Only the player can accept, decline or leave on behalf of the human country.
Foreign members make [their own withdrawal decisions](#reviewing-current-memberships).
Management is configurable, and a save without the membership cursor stays idle.
This policy is independent of the older peaceful pilot allowlist.

- SDK 1.5.7 `sp2_alliance.cpp` and `sp2_ai.cpp` lines 40–50 count the
  applicant's agreements. More than three preclude an initiative.
  A pending offer occupies its participants until it is resolved.
- `sp2_ai.cpp` lines 2086–2187 and 2533–2575 check public agreements
  before creating one. Entry requires at least 60 with each participating
  member absent pressure. The command handler rechecks eligibility, war
  status and conditions. The planner skips pressure, unresolved membership,
  prior original membership and the applicant's own suspension.
- A private proposal includes active countries with relations strictly above
  60 and military ranks within five places. The ranking used here is the
  module's military ranking. At least one partner must be a new ally.
  A proposal uses side A and the mandatory no-war condition. Each foreign
  invitee evaluates the current roster including outstanding invitations.
  A missing grant or an indeterminate reply rolls back the whole proposal.
  A legitimate refusal is a completed response.

The clock, deterministic ID order, original-roster duplicate check and
limit of one initiative per participant per review are OpenPower choices.
The SDK does not establish this frequency. The policy does not imply that
every eligible real-world pair will form a new alliance. See the
[installed and controlled checks](../history/free_play_readiness.md#foreign-alliance-check).

## Economic partnership proposals

After voluntary entry, an eligible foreign administration can seek a
partner if its resource factor is below 0.9. The server reuses the
political supply calculation across all 27 sectors. A sponsor needs a
unique, complete resource ledger with finite, nonnegative production,
imports, exports and demand. Each pair needs one observed relation
above 20 and no active war. Sponsors ranked 1 through 100 send private
offers. Lower ranked sponsors send public offers. These tests follow
SDK 1.5.7 `sp2_join_friendly_treaty.h` line 8,
`sp2_join_friendly_treaty.cpp` lines 218–235 and 271–284, and
`sp2_constants.h` line 782. The separate planner in `sp2_ai.cpp`
uses different rank and relations tests.

OpenPower prioritizes the lowest resource factor, then the highest
relation and finally ascending sponsor and partner IDs. Each managed
participant must have a valid grant and enough current annual surplus
to cover its projected share. A government admitted earlier in the
review skips the proposal round. Each participant can enter one new
pair per review. Outstanding economic invitations and ongoing bilateral
partnerships reserve their participants. Original bilateral signatories
do not approach the same partner again after rejection.

The player can receive an offer even during a deficit. Only the player
can answer it. For two managed countries, the second government uses
the same response policy as for a player offer. A failed response
command rolls back the entire proposal. This limited policy does not
initiate group offers or create a common market as a fallback.

## Public sector purchases

The market system [plans public commodity orders](03_economy_and_budget.md#public-commodity-orders)
once per global market for enabled foreign administrations. It checks
the same principal used by foreign treaty responses. The plan consumes
no monthly fiscal turn. Inspection and control remain separate.

## Ranked Free Play budgets

Full foreign administrations with the ten program lines and a demand base
make one full program review every twelve 30-day decisions. Split the sorted
foreign roster into twelve groups. The zero-based ordinal times twelve
divided by roster size, rounded down, selects the month. The persisted
controller decision counter selects the current month. No wall clock or
new random draw participates. A review never replays lost decisions
against invented past inputs. The SDK calls `ExamineBudgetReadjustment`
at the end of an AI iteration. The cycle here is an independent schedule.
The units of the installed `ITERATION_PERIOD` are unverified.

Use the current annual ledger, active war participants, treasury, program
ratios and country preferences. Rank the ten programs by
`CalculateProbabilityOfAction` with the targets from SDK 1.5.7
`sp2_ai.cpp` lines 940–1222. Infrastructure is neutral. At war increase
research priority by 0.5 and reduce tourism and IMF priorities by 0.5.
Break ties in `EBudgetExpenses` order, which differs from Apply order.

| Condition | Proposal |
| --- | --- |
| Interest exceeds total receipts | Halve eligible ratios. Protect programs when the cut would lose more in receipts than it saves. |
| Annual deficit | Start with the lowest priority. Cut ten percentage points from the first line, reducing the cut by half a point per rank. Stop when projected spending is covered. |
| Nonnegative cash and a sufficient surplus | Start with the highest priority. Add five points to the first line, reducing the increase by half a point per rank. Trim the final increase to preserve the larger of 5% of receipts and the profile tax buffer. |
| Debt with a sustained surplus after interest | Restore previously released capacity under the additional limits below. |
| Missing required inputs, no expenses, break-even or insufficient surplus | No funding order. Other eligible monthly decisions can still proceed. |

Each step clamps to the legal range. Respect existing field cooldowns
and account for the loss of current net tourism receipts before a cut.
Never spend anticipated additional tourist receipts. The debt, tourism
and reserve protections are local safeguards. The field step for this
joint review follows the ranked rules. The profile's small step and
released-capacity limit still apply to the standalone single-field policy.
In other months the controller considers tax and resource changes first.
Only an idle monthly decision can consider an interim cut or the limited
reopening below. Skip a ranked reduction that would take any funded basic
service (healthcare, education, infrastructure or telecom) to zero. Keep the
remaining priorities and their original step sizes.

An indebted administration needs eight consecutive positive net settlements
and room below the initial weighted program share. The debt emergency
guard still blocks expansion. For each observed settlement annualize
`(after − before) × 365 / elapsed_days`. Require valid positive durations
and finite results. Apply the reserve to the lower of the current net
projection and the weakest annualized observation. Limit additional
commitments to the smaller of that remaining surplus and the value of
the released program share at current demand. This protects ongoing
repayment in the projection. It cannot guarantee future cash flows.
The observed repayment rule is a local safeguard, independent of the
SDK's ranks and step sizes.

When a country qualifies for recovery while repaying debt in peacetime,
first consider any fully unfunded healthcare, education, infrastructure
or telecommunications program. Retain the original order within each
group and the step calculated from each program's original rank. Skip
blocked programs. Apply the same cap on the total increase, even if
the remaining amount can reopen only part of one service. For example,
reopening a program at rank nine still permits only half a percentage
point. As soon as a service receives funding, it returns to the ordinary
group on the next review. The rule changes neither deficit cuts nor
wartime priorities. Solvent countries retain the original ranking at annual reviews.

This is an independent sandbox policy for allocating scarce recovery
funds. The SDK budget review has no such preference. See the
[paired replay](../history/treasury_and_diplomacy.md#restoring-unfunded-services).

### Coordinating recovery between annual reviews

After eight consecutive primary losses, a managed government in debt may
use an idle peacetime decision for one additional ranked non-basic cut.
Require valid GDP, human development, tax and corruption data. Subtract the
current interest charge from projected expenses. Even the extra personal
receipts available at 40%, net of corruption, must leave a primary deficit.
Never assume a tax reduction when the current rate exceeds that ceiling.
Respect cooldowns, eligibility, lost tourism and the existing annual emergency
rule. An interim cut uses the standard budget receipt and counts as a cut.
Do not apply this exception when interest alone exceeds receipts.

Use the same settlement history for resource orders. During sustained
primary losses, target legal private surplus sectors with actual sales.
Rank by the lesser of sold exports and the current surplus times the
available rate increase. Keep the ordinary 1.5× step and cap both sector
and combined tax at 75%. Equal candidates retain the normal resource scan
order. Wait when no trade qualifies. While paying down debt with eight
positive net postings and a nonnegative projection, hold resource taxes.

For governments with eight positive net settlements and no debt, reserve
room for closed basic services before investment or resource tax relief.
Production investment requires positive cash and projected revenue above
110% of expenses. Spend at most a quarter of cash. With eight positive net
settlements, also cap spending at a quarter of the lower of projected
annual surplus and the weakest annualized net gain. Retain the existing
25/10/5/2% tiers and authoritative payment.

### Investment selection on live markets

Decision `9a067768` applies to managed countries with a market order book.
Require a legal industry, positive production of at least one unit, actual
trade and enough demand for the entire selected step. For substitution,
bound the expansion by the domestic shortage, gross imports and the current
order. For exports, require proven sales and a global shortage. Count only
open purchases from reachable active buyers, allowing for gross fills,
remaining purchasing capacity, war and directional embargoes. Subtract
unsold domestic surplus before counting room for expansion and cap it at
the volume already sold.

Estimate the annual net fiscal effect using personal income tax, development,
the private trade tax or public quarter-value flow, the contribution of
private trade to GDP and the corruption charge on receipts. Reject a loss
or a zero return. For each sector use the largest affordable tier fully
supported by that demand. Rank by projected annual fiscal gain divided by
payback in years. Break ties in SDK scan order, with drugs last. Do not
book projected income or change the player's orders. A live book with no
eligible project may still support ordinary resource tax relief.

Legacy snapshots without order books retain the prior deficit and market
share scan. With eight net gains and partial trade data the earlier
gross-import and filled-export ranking remains available. The
[calculation and limitations](../economic_growth.md#192-managed-investment)
describe the policy and its evidence.

These are port policies for optional foreign administrations. The normal
market retains its public-order budget and settlement rules. See the
[installed comparison](../economic_recovery.md).

### Reopening between annual reviews

When a peacetime administration has no other monthly order, the same
recovery test may reopen zero-funded basic services even after it has
repaid its debt. A positive treasury alone cannot qualify. Mark
every other line unavailable for this decision. The planner retains
each program's rank and cooldown and uses the same weakest settlement,
current net projection, reserve and released share. A country cannot
use this path to cut spending, top up a positive ratio, spend during a
debt emergency or replace an eligible monthly order. The first positive
allocation removes a line from consideration until the next annual
review or another closure. The normal burst limit still applies.

This scheduling exception is an independent playability decision.
SDK 1.5.7 `sp2_ai.cpp` lines 60–85 link budget review to AI iteration,
without establishing our monthly opportunity. An accepted reopening
increments `program_reopen` and `program_fields`. Only full reviews
increment `program_reviews`. See the [paired continuation](../history/treasury_and_diplomacy.md#reopening-between-annual-reviews)
for funding sizes and the debt tradeoff.

The controller queues one `BudgetAction` under a live foreign grant.
Validate scope and principal again at dispatch. No tax, law, player grant
or arbitrary field can be inserted into this packet. The authoritative
handler uses the [same atomic Apply](03_economy_and_budget.md#funding-decisions)
as the player. A single receipt governs the burst count and affected field
cooldowns. Free Play checkpoints must still have empty pending queues.
Player advisers remain off. Sparse and standalone scenarios keep their
existing controller paths.

## Foreign income tax decisions

In managed Free Play, keep the player under manual control. Evaluate
completed settlements in posting order, including distinct intervals
that share a commit minute. Negative cash and a current gap are required.

- Two consecutive primary losses permit a response to the primary deficit.
  Add back interest on each interval's opening balance to identify that loss.
- Eight consecutive indebted settlements with annualized net gains below
  the annual interest on each opening debt qualify for a repayment plan.
  This includes interest-only shortfalls and slow positive repayment.
  Target a net annual surplus equal to current annual debt service.
  This declining target uses the existing sovereign rate. The tax calculation
  covers expenses, interest and that surplus. A smaller remaining balance
  automatically lowers the goal. A fully funded projection needs no increase.
- Incomplete, non-finite or shorter histories cannot establish persistent
  slow repayment. Standalone controllers retain their previous policy.

The ledger reprices corruption on receipts. For demand-funded budgets,
solve for the required receipts using GDP × HDI / 4 and the share left
after corruption. The actual proposed step must increase booked receipts.
Approval and stability pressure
reduce the fiscal priority. The existing profile step, inertia, burst and
selection limits still apply. A qualified increase can proceed in a debt
emergency. Spending increases remain blocked.

The SDK 1.5.7 action files `sp2_raise_taxes.cpp` and `sp2_lower_taxes.cpp`
schedule a 180-day wait. `sp2_ehe_constants.h` defines the one percentage
point minimum. The module applies a shared wait in either direction using
the longer of 180 days and the profile cooldown. The two-settlement test,
shared wait and 40% ceiling are conservative pilot choices. The ceiling
avoids the stability penalty above 40% in `sp2_world_behavior.cpp` and
does not restrict manual orders. A normal profile moves at most two
percentage points per decision. The existing domestic command reprices
annual taxes and applies the relative approval change immediately. Cash
changes at settlement. See `tests/test_fiscal_response.py`.

Rejected decisions wait four times the applicable cooldown. Receipt
handling and checkpoint validation share `fiscal_wait_minutes`. With
the normal profile an income-tax rejection can legitimately wait 720
days. A program rejection can wait 360 days. The loader rejects either
timer beyond its field-specific bound. See `tests/test_country_management.py`.

### Suspending foreign administrations

On Free Play restore and before changing management, the server checks
the full set of country grants. Only the player and the active foreign
controllers may hold grants. Each must hold its own country. A manual
or suspended game has just the player grant. An extra alias invalidates
the roster even when it names a real country. Rejection preserves the
existing policy history, clocks and grants. This check belongs to Free
Play sessions. Separate headless exercises may use custom controllers.

The owner can stop and restart foreign management through the paused
session command. Stopping revokes the foreign grants and empties the
active controller registry. The checkpoint retains each foreign country's
fiscal history, counters, allocation ceiling, cooldowns and next review
minute in `sp2_suspended_fiscal_reviews`. It stores no grant or pending
command in this record. Saved deadlines continue to age in game time.

Restarting issues fresh grants only for eligible foreign countries.
The first review uses the original monthly slot strictly after the current
minute. Missed reviews produce neither commands nor decision counts.
The loader and restart command reject invalid suspended rosters, clocks
or policies. Legacy stopped saves without this history still start with
the original staggered first month. The launch option applies only to
new games. The player's advisers remain off.

## Deploying available equipment

Only enabled foreign administrations with an imported v7 sale list can
automatically mobilize infantry, ground, air or naval reserves. New equipment
is considered on a scheduled country turn, even during peacetime.
Listed units stay on the market unless a verified decision to continue
fighting permits the primary belligerent to recall eligible equipment.
[Placement and arrival](05_military_and_covert.md#managed-reserve-deployment)
use the same authoritative deployment state as manual capital orders.
The installed test uses a controlled acquisition by country 9. The
decision to deploy, destination and completion are autonomous. It does
not establish that an administration can choose what to purchase.

A separate test in `tests/production_market_stock.py` issues a controlled
war declaration for country 9 against the manual country, then forks a
checkpoint before the first review. Continuing the war recalled three
eligible lots and started deploying them. Settling before the review
preserved all 540 offers. The continuous and restored war branches
matched across all 29 tables. The Australian naval reserve entered
deployment at a verified site. No test order asked for recall or deployment.

## Wartime equipment orders

On a scheduled review, a primary belligerent that chooses to keep
fighting can place an order through the regular military handler. This
requires a foreign controller, an active country, a complete v7 market
and a budget projection. Player advisers remain off. A country fighting
multiple wars uses its strongest opposing principal for one purchase
decision per review. Existing requests for the same type prevent another
factory order. No extra decision clock or persistent draft is needed.

The decision follows SDK 1.5.7 `sp2_ai.cpp` lines 1638–1684 and
1702–2083 and `sp2_ai.h` lines 28–51. Compare the two rosters,
including direct allies once. Order only at a disadvantage. Cap the
opposing value divided by own value at five, using five when own value
is zero. Pick the lowest ranked branch. Consider the navy only when the
country controls a verified home coast. Break ties in ground, air, naval
order. Multiply the ratio by ten for ground, five for air or one for
naval equipment and truncate. Select the first type below its target
share, using single precision at the
threshold. The final type is the fallback.

| Branch | Type IDs and shares in decision order | Fallback |
| --- | --- | --- |
| Ground | 2 at 30%, 6 at 30%, 5 at 20%, 3 at 15% | 4 |
| Air | 8 at 38%, 10 at 22%, 7 at 20%, 11 at 10% | 12 |
| Naval | 13 at 40%, 15 at 25%, 16 at 15%, 17 at 10%, 19 at 5%, 9 at 5% | 18 |

The naval denominator includes type 9 and type 18. Type 14 is absent
from the SDK count. Keep the fallback even when the preceding thresholds
sum to one. Use naval research for both valuation and domestic design.

For outside purchases, add positive cash to the positive part of
`((1.1 + 0.15) * revenue - expenses) / 0.275`. Compare unadjusted quotes.
The regular transaction applies the used discount or export markup once.

1. Prefer the most expensive affordable advertised reserve strictly
   above the best own or shared design price. Without such a design,
   estimate its price only from a complete observed branch research row.
   Use floored levels and zero ground stealth and countermeasures.
   Buy at most the listed quantity. Skip training, hostile and embargoed stock.
2. Otherwise consider eligible treaty producers accepting orders with
   positive production capacity. Prefer the most expensive affordable
   supplier design. Check grants and eligibility again when submitting.
3. Otherwise use the best own or shared design fitting two years of
   military production at current GDP and economic health. If the most
   expensive model fits, compare its twelve characteristics with the
   floored research levels. Consider a new design when any level has
   improved or there is no domestic or shared model of this type.
   If the most expensive model exceeds the ceiling, use the best
   affordable existing model without attempting an upgrade.

SDK 1.5.7 `sp2_ai.cpp` lines 1286–1359 check all twelve branch levels
before setting ground stealth and countermeasures to zero. A complete
observation and at least level one in each field are required. The
resulting design has to meet the same price ceiling. Reuse identical
specifications even on price ties. For a new model, recheck the live
decision and issue `create_design` followed by `build_units` in one
transaction. A failed build rolls back the design and any charges.
The local label uses country, type and design IDs because the source
name generator is unavailable. This path adds no player commands.

The SDK does not supply the bodies of `FindUnitTypeRanks`,
`TotalUnitsValueWithAllies` or `TotalUnitType`. The implementation uses
roster quantity times design price including reserves, active country
rank with country ID breaking ties, and counts in the listed types.
The strongest-opponent rule and suppression of duplicate production
and reuse of identical specifications are local scheduling choices.
Peacetime force planning remains open. These decisions
cannot declare war.

`tests/production_war_procurement.py` stages declarations and later peace
through the server. It supplies no buying or deployment command. With
normal supply, country 7 designed and ordered 25 type-8 units. Country
12 bought a used lot. A control with air stealth locked kept the earlier
type-8 design. After withdrawing the 56 type-8 listings through their
sellers, country 77 chose country 87 as producer in a controlled
pre-existing bilateral conflict. With a new declaration against 183,
country 87 joined the opposing coalition before the first review and
no foreign order was placed. Checkpoints cover both outcomes.
The restored delivery worlds matched the continuous worlds
daily through the last deployment, including time, globals and 32 tables.

The paired test with countries 64 and 70 in `tests/production_naval_reserves.py`
observed a purchase of five used ships and a domestic order for three
ships in a controlled bilateral setup. With new declarations, country
70 entered the first war as a defender and built five ships. Two
reinforced its existing fleet 1529 and three formed new groups. Both
scenarios reached sea by day 40. An isolated comparison for all 193
foreign countries retained the previous ground and air decisions as a
control by removing only the coastal column. Fifteen decisions changed
when that evidence was available. Twelve chose ships and three did not
find a qualifying naval order. A selected branch without a suitable
order does not trigger a purchase in a different branch.

## Foreign declarations

An explicitly enabled Free Play roster stores a separate due minute for
each foreign country in `sp2_next_conflict_reviews`. The initial wait is
the 90-day diplomatic interval. The next eligible national turn starts
the next interval. Orders settle at the committed scheduler boundary.
Pending minutes for a later day cannot date a declaration. Pause and
reload preserve this clock. An older save without it requires switching
foreign administration off and on to opt in. The player has no such clock.

**Decision evidence.** SDK 1.5.7 `sp2_declare_war.cpp` lines 12–102
and 135–149 consider opponents of allies first, check severe hostility
and compare the acting country's unit value against the opponent's value
times 1.25 minus aggressiveness. The strict multiplier comparison uses
the whole factor `(1.25 - aggressiveness)`. An ally's opponent must be
below −90 plus 20 times aggressiveness. Otherwise a candidate must be
below −60. OpenPower follows the comment's lowest-relation preference.
The SDK's assignment inside that loop is reversed. The willingness check
uses only verified positive contributions from military strength, completed
research and observed third-country relations. It awards no unproven
capital-route bonus. This can omit an initiative relying solely on that bonus.

**Coalition consent.** `sp2_ai.cpp` lines 337–372 and 2777–2855
supply the invitation order and independent response test. The sponsor
compares unit values including the potential opponent's allies. Eligible
foreign partners have relations of at least −20 with the sponsor and
at most −80 with the proposed opponent. They evaluate the original
group, their own relations and its combined unit value. These requests
carry no pressure. The server rechecks each participant's grant and
applies the whole declaration in one military transaction. A prospective
participant cannot commit the player. No legacy treaty invitation can
start a war. The player can still choose a side in War List.

**Scope.** The SDK does not expose the full EHE action selection or
`ShouldBeActive()`. This module evaluates new foreign requests at the
scheduled review, records the sponsor as principal and includes only
affirmative foreign answers. It does not implement negotiations over a
pending request, a player invitation to the attacking coalition or a
persistent public war treaty. Existing allies are excluded as opponents.
An engaged country cannot start a second conflict automatically. A
former principal opponent needs a dated settlement, observed recovery
to at least −60 and subsequent deterioration below that line. Each
participant waits a full diplomatic interval after the last settlement
before initiating or co-initiating any new offensive. Save the settlement
minute with the war. Older saves can supply dates from retained news.
A review during recovery does not consume a fresh interval. Defensive
participation and manual commands remain available.

Under Block 17, after the existing force and consent checks, compare the
committed attacking coalition with the target and its active allies.
Use the [offensive peace assessment](05_military_and_covert.md) with
the sponsor's budget and expected stability. Require a continuation
score of at least 0.5 so that withdrawal is not the more likely result
at launch. A partial projection blocks initiation. Sparse scenarios
without either fiscal receipts or expected stability retain the original
force test. These are OpenPower policies. See
[the installed investigation](../war_and_debt_audit.md).

## Defensive participation

Only a country with an explicit foreign administration grant can volunteer
at declaration or on its scheduled turn during a war. The player's country is always
excluded. Imported wars and checkpoint loads do not issue new declarations.
See SDK 1.5.7 `sp2_ai_general_event_handler.cpp` lines 311–319,
`sp2_ai.cpp` lines 497–594 and 627–730, `sp2_data_control_layer.cpp` lines 1594–1692
and 1856–1866. This supersedes the early unconditional defense assumption.

New worlds use the last confirmed [profile setting](native_client.md#in-session-settings-and-autosaves)
or import `GameOptions/AI_AGGRESSIVENESS` from the local `sp2_cfg_client.xml`.
The checkpoint stores `sp2_ai_aggressiveness`. Missing options and earlier
saves use the server default of 0.5 (`sp2_server.cpp` line 37).
The meter uses a normalized fraction. No additional quantization is applied.
Changing it updates subsequent conflict reviews and defensive decisions.
It cannot enable foreign management, grant authority or reset review cursors.
SDK 1.5.7 references include `sp2_game_options_window.cpp` lines 295 and
390–406, `sp2_fsm_connecting.cpp` lines 108–121, `sp2_general_event_handler.cpp`
lines 717–729 and `sp2_data_control_layer.cpp` lines 1811–1819 on the client.
Retaining the saved world's level on restore is a deliberate replay safeguard.

The server evaluates candidates in country ID order against one snapshot.
It projects the primary pair's new relation of −100 for the opposing unit
value total. Mean affinity toward all current attackers must be at most −90 plus 20
times aggressiveness. Defender affinity gets a 50-point bonus for a current
alliance and must reach 40. The difference must be at most −80. The unit
value of countries below −80 toward the attacker must exceed the SDK
fraction of the current attacking side's combined unit value, 0.3 + 0.65 × (1 − aggressiveness).

The decision then needs more than three points. Alliance contributes two.
One point each comes from raw affinity above 30, shared geographic group,
superior unit or strategic value, a top-15 defender economy, stability
above 0.4, revenue above 80% of expenditure and economic models within
0.1 of one another. Only observed facts earn points. In particular,
strategic asset value is unavailable in the current v7 import, so only
conventional value can currently earn the superiority point. Expenses
use the same live projections as economic aid. Unit values use observed
quantities and design prices.

Each declaration refreshes the actor's observed opposition in
`sp2_war_opposition` (SDK `sp2_data_control_layer.cpp` lines 1848–1866
and 7889–7894). A new conflict can change an older war's assessment.
Reload preserves this observation. Unknown opposition or an undated war
precludes a delayed entry. Neutral candidates need unique relations with
each attacker and the principal defender. A confirmed entrant can review
stock and mobilize reserves in the same step. Player wars report an entry
through the existing notification history.

The offensive branch at lines 595–597 cannot pass the earlier relation
gate at lines 524–526. New [foreign declarations](#foreign-declarations)
use a separate decision. [Third-country responses](05_military_and_covert.md#third-country-response-to-war)
precede opposition measurement and volunteer selection. Coalition exits remain incomplete.
See `tests/test_war_intervention.py` and `tests/production_intervention.py`.

### Passage for co-defenders

A managed principal defender can offer private bilateral passage to
a stronger co-defender on the principal's turn (SDK `sp2_ai.cpp`
lines 657–677). Both ranks must be observed, the relationship positive
and the pair neither allied nor hostile. Anarchy prevents sponsorship.
The host is on A. The guest
receives an invitation on B with the not-at-war condition. Pending,
active and suspended agreements preclude duplicates in either direction.
The server remembers an offer per war and guest to avoid asking after a
refusal. This retry policy is a Free Play choice.

Only explicit consent enables passage for the player. A managed guest
uses the existing military access assessment including third-country
objections. Missing evidence rolls back both commands. Neither a shared
enemy nor an outstanding invitation grants passage. See
`tests/test_defense_access.py` and `tests/production_defense_access.py`.

## Foreign battle withdrawal

At the normal country review, a managed participant can order a retreat
from a live battle. Resolve the surviving types at the local encounter.
A sea battle includes only the recorded fleets, even if another fleet
of the same country is nearby. Check hostility against every opposite
country. Require the existing Free Play grant, the installed retreat
strategy for that domain and a formation for each surviving type.
Leave the player's orders and any retreat already in progress alone.

Use the installed gun and missile efficiencies for each ordered pair
of types. Both values must be explicitly zero for **every** pairing of
the country's current types against all its opponents before withdrawal
is considered. A defender also needs a positive opposing matchup. In a
mutual stalemate the attacker can withdraw without the defender ceding
the region. Missing, duplicate and non-finite entries cannot establish
inability. Distance, detection rolls and current ammunition do not
trigger the decision. The test is deliberately conservative when the
matrix permits a weapon the individual design does not carry.

The server sends the regular `battle_strategy` command. Movement and
exit follow the existing formation rules. The order and the scheduler
survive checkpoints without an extra timer. The same matrix prevents
new fleet assignments or land reinforcements against a confirmed
ineffective matchup. A group that cannot engage any present enemy does
not satisfy the local land support requirement. Empty occupations are
still eligible for recapture.

The zero-efficiency test follows SDK 1.5.7 Server/Source/sp2_combat_arena.cpp
lines 302–310. The decision to withdraw, the defensive condition and the
assignment filter are Free Play policy. Independent reference decisions
and broader loss-based strategies remain open. See the
[controlled comparison](../history/free_play_readiness.md#foreign-battle-decisions).

## Economic events in Free Play

The isolated REGION extraction joins all nine SDK economic event
probabilities to political regions by REGION_ID as Float32.
Checkpoints without these inputs keep their previous behavior. New
sessions do not need an external database after restoring a checkpoint.

Before a country's hourly callback, use the elapsed days since its last
iteration and its regional population shares. Test the nine monthly
rates in SDK order. Each positive rate has threshold
`rate / 30 × population share × elapsed days`, in single precision.
The first successful draw in each region wins. A country can have more
than one affected region. See SDK 1.5.7 `sp2_data_access_layer.cpp`
lines 578–586, `sp2_country_data_holder.cpp` lines 217–230 and
`sp2_world_behavior.cpp` lines 1939 and 2104–2158.

The scheduler previews later callbacks and stops the batch before a
shock. Earlier countries finish their economic work before that event.
The next scheduler step applies the shock inside the authoritative
transaction, before the new country's iteration. Region IDs determine
draw order. The module uses a separate SeededRandomSource for each
scheduled game hour, seeded by `(2001 << 32) + hour`. Repeating a
preview or restoring the same cursor leaves future draws unchanged.
The regional preview caches up to 1,024 tuples of rounded daily rates.
The cache holds no RNG, elapsed time, population shares or outcomes.
This stream is independent of combat. It does not reproduce the native
random sequence or model competition from other event categories.

Stock market crashes, depressions and booms affect a country and
its partners. Economic partners are the union of active side-A
co-members in active common markets, research partnerships and economic
partnerships. Exclude the target. Each partner is affected once per
event. Cash changes use the four annual revenue fields even when the
country is in debt. Reductions in raw regional output have a floor of one
for a resource with positive national production. Subsequent regional
updates recompute national supply. See `sp2_world_behavior.cpp` lines
2407–2458, 2612–2677 and 4424–4445, and `sp2_data_control_layer.cpp`
lines 4509–4544.

The remaining six events affect a single region or its political owner.
Poor harvests reduce cereals by 5% and fruit and vegetables, meat and
dairy by 2%. Bountiful harvests add 6% to cereals and 3% to meat and
dairy. Livestock epidemics reduce meat by 4%, dairy by 2%, approval
by five percentage points and cash by 0.5% of annual revenues.
An ore discovery adds 10 million minerals, 20 million iron and steel or
one million precious stones with probabilities 40%, 40% and 20%.
An energy discovery adds 10 million electricity or 15 million fossil
fuels with probabilities 60% and 40%. Wealth discoveries credit
100 million to the treasury. All three discoveries add seven percentage
points of approval before clamping. See SDK `sp2_constants.h` lines
1247–1266 and `sp2_world_behavior.cpp` lines 2459–2528 and 2623–2633.

The last 100 records in `sp2_economic_events` retain hour, region,
country, event type and partner count. The economic filter in Event_Log
controls visibility. Selecting a located record and pressing btnGoto
focuses the camera without a command, inspection change or change of
authority. See `sp2_event_log_window.cpp` lines 118–160.

## Controller grants

Use register_controller with an explicit host grant and a frozen Controller. The registry in GameState.globals holds the configuration, next integer simulation minute, elapsed decision slots and pending dataclass payloads. The scheduler processes players in sorted order before the market. Each pending intent enters current_actions once on a due tick. The objective supplies the concrete GameAction type and operation allowlist. Existing systems validate and return their usual per-tick result streams. Read them before the next tick. Revocation suspends the queue. The opt-in pilot runs only for explicitly enabled controllers.

Snapshots return detached country, party and resource tables. The registry is host-owned. The controller must never receive the mutable GameState as its decision input. Engine save and restoration preserve the registry without a second persistence format.

The installed EHE configuration describes objective review periods, inertia, planning depth and action/objective experience entries. SDK public AI interfaces separate beginning and finishing an iteration. Future adapters need explicit ID mappings, timing units and lifecycle semantics before enabling evaluation. No external weights, behavior implementation or data files are bundled. Controlled event replay stays separate from autonomous selection.

See the [port parity audit](../port_parity_audit.md) and [technical debt register](../technical_debt.md) for current evidence and limits.

## Full-world pilot update

BYOD records only normalized inertia, objective review period and maximum plan depth metadata in the external manifest. The installed EHE file parsed successfully. SDK public interfaces identify iteration start and finish. Timing units, experience weights, original objective identifiers, planner semantics and numeric action mappings remain unsupported. No original policy is imported.

| Independent objective | Detached query | Existing command |
| --- | --- | --- |
| fiscal | Country tax and budget fields plus the controlled tourism funding basis | DomesticAction rate fields |
| resources | Own wide market row | DomesticAction resource rates and flags |
| laws | Own country flags | DomesticAction policy switches |
| parties | Own parties and governing ID | DomesticAction party status |
| research | Country research flags | SP2MilitaryAction research starts |
| settlement | Own country only | Peace offer requires external war context |
| treaties | Own country only | Diplomatic lifecycle requires an explicit treaty ID after creation |

The standalone pilot restricts decisions to eight domestic fields. For managed
Free Play the host additionally exposes the actor's active war status to
the replaceable budget planner and validates a separate program-only
command. This grant does not authorize new wars. The separate development
review limits new proposals to civilian collaboration under the same
country identity.

The fiscal pilot compares the annual saving from a tourism cut with
the annual net receipts it risks losing. Only jointly controlled regions
currently above the [tourism threshold](03_economy_and_budget.md#regional-production-and-tourism)
contribute to this estimate. The host sums 5% of their raw production
in region order and passes only that country's aggregate to the policy.
After the corruption deduction, a larger revenue slope than the funding
cost blocks the cut. This local estimate assumes constant production and
the same threshold branch. Future population, war and funding changes
can move a region across the threshold. See `tests/test_pilot.py` for
the control, occupation and low-income cases.

### Controller lifecycle and financial safeguards

Fiscal and diplomatic controllers now share one lifecycle contract: the accepted-action budget (`max_changes` / `max_actions`) bounds activity **bursts**, not the controller's lifetime. After one full idle `cooldown_days` window without an accepted action the budget refreshes, so prolonged equilibrium does not permanently disable adaptation to material change (debt emergency for fiscal; relationship collapse or treaty deterioration for diplomatic). No new policy coefficient was introduced; the refresh horizon reuses the existing cooldown safeguard. Legacy saves without `last_changed_minute` / `last_accepted_minute` refresh once on first review.

Structured no-action diagnostics make fiscal inactivity measurable (`sp2_fiscal_review_diagnostics`, plus per-controller `last_skip`), mirroring the diplomatic vocabulary: `skipped_inactive_country`, `skipped_budget_exhausted`, `skipped_missing_fiscal_inputs`, `budget_refreshed`, `no_choice`, `choice_queued`, `accepted`, `rejected`, and per-guard block counters (`blocked_debt_guard`, `blocked_reserve_guard`, `blocked_tax_relief_deferred`, `blocked_inertia`, `blocked_cooldown`, `blocked_step_limit`, `blocked_protected_policy`).

Financial safeguard semantics are explicit and tested (tests/test_pilot.py::test_fiscal_safeguard_semantics_distinguish_tradeoffs_from_violations):

- **Debt guard** — under emergency debt (`-cash > tax * debt_limit`), spending increases are blocked (`blocked_debt_guard`); ratio-expense cuts remain eligible as the legitimate reduction path.
- **Reserve guard** — ratio-expense increases require released headroom and a balance above `tax * surplus_buffer` plus the incremental commitment; exceeding headroom is blocked (`blocked_reserve_guard`) while within-headroom reallocation is a legitimate trade-off.
- **Tax relief deferred** — income-tax cuts are blocked while cash is negative; with positive cash the same cut is a legitimate approval trade-off.

The full-world trial cash-floor assertion was corrected to preserve these distinctions: untouched countries (no accepted autonomous change) share the control seed and must match control cash within tolerance, while countries where the controller chose policy trade-offs are judged by diplomacy neutrality against the fiscal-only arm (tests/full_world_peaceful_trial.py, tests/diplomatic_pilot_trial.py). Chosen tax relief or reallocation legitimately reduces surplus relative to the control and is not a safeguard violation.
