# Free Play · Debt, relations and opportunities

[Block 16 roadmap](spec/07_roadmap_and_reusability.md#block-16--fiscal-recovery-relations-and-diplomatic-opportunities) · [Block 15 baseline](strategic_free_play.md)

## What the first year revealed

A control replay used the Block 15 simulation with the US under manual control. At each checkpoint the [fiscal ledger](../modules/sp2/pilot.py) projects annual income and spending on the current base. The rows below partition governments with negative cash. The projections are distinct from observed cash flows and include the player.

| Day | Primary balance below zero | Primary balance covers programs but falls short of interest | Covers expenses including interest | Total with debt |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 166 | 8 | 12 | 186 |
| 90 | 146 | 13 | 32 | 191 |
| 180 | 122 | 17 | 48 | 187 |
| 365 | 91 | 22 | 74 | 187 |

To locate bilateral deterioration, a temporary observer compared the relation column immediately before and after each `GameState.update_table` write to `sp2_relations` in this replay. It grouped threshold crossings by the calling function. These are write counts. A pair can cross more than once. At day 180, reactions to offensive declarations accounted for 17 downward crossings to −80 or worse and direct hostility for two. By day 365, reactions accounted for 98, direct hostility for three, covert changes for three and domestic actions for eleven. Domestic actions and convergence each accounted for fourteen upward crossings. The initial pair plus these net changes reconcile to 88 pairs at day 365. The pressure rates and ten-year convergence formula were left intact.

## Decisions in play

**16.1 Fiscal recovery.** For recurring primary losses a tax change must improve actual booked receipts at the proposed rate. The previous comparison used the old rate on the new tax base. It could reject an effective change before evaluating the step. The [review](../modules/sp2/pilot.py) now checks the rounded and capped step, including custom proposals. Managed governments still showing a primary gap after eight consecutive primary losses also price interest into the target. Interest alone cannot trigger an increase. The 40% rate cap, 180-day minimum cooldown, maximum step and political checks remain. No balance is reset and no money is issued by a review.

**16.2 Relations.** The [autonomous attacker](../modules/sp2/conflict_review.py) checks its existing aggression-dependent force threshold again after recruiting partners. Only commitments from consenting countries with positive force value count against the defensive alliance already used for recruitment. This additional check is an OpenPower policy. Separately, [offensive accession](../modules/sp2/systems/sp2_military.py) applies observer reactions only for a newly hostile primary defender. This follows the SDK 1.5.7 JoinAWar distinction. Direct hostility still applies to all opposing parties. The accession correction alone does not explain the historical decline.

The first iteration still produced 152 pairs at −80 or worse in the US campaign and 135 in the Ukraine campaign after a year. The previous counts were 88 and 98. By day 730 the first iteration had 603 and 601 such pairs. One attack in the US run involved 130 countries. The US run included a distant declaration between the UK and India even though their peacetime relationship target was positive after settlement. A reaction to one declaration can create the next attack opportunity.

The subsequent policy keeps the live hostility requirement below −60. In worlds with policy-based relationship histories, starting a distant war also requires a relationship target below −40, the existing dislike threshold. A verified land border or a qualifying opportunity to help an ally is sufficient strategic interest without that additional forecast. Each potential co-initiator must independently have a border with the target or a hostile long-term target relation, in addition to meeting existing consent checks. Legacy relations without policy histories retain the previous selection rule. These constraints apply to autonomous selection, not to player orders.

**16.3 Diplomatic opportunities.** In managed Free Play the player's Mail can highlight one open common market, economic partnership and research partnership each. These are public entry options, counted separately from direct invitations. Ranking prefers higher mean relations with current members, then lower annual dues and lower treaty ID. Positive mean relations and complete observations are required. The player must be eligible under the current treaty conditions. Prior original members, pending, suspended or disputed rosters and unavailable quotes are omitted from suggestions. The [fee projection](../modules/sp2/treaty_finance.py) uses the prospective membership and economic weights. Mail and the treaty detail window use the same estimate. Opening a notice only selects the treaty. The normal Join action submits the order and rechecks eligibility.

## Reproduction

With the installed world, run both cases from the SP2 repository. They reuse the [Block 15 observer](../tests/production_gameplay_audit.py) with additional fiscal, relationship and public membership checks.

```powershell
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -qs tests/production_gameplay_audit.py
./quality.ps1 -Mode verify
```

The main histories use no player orders. The US and Ukraine retain manual control in their respective sessions. Each checkpoint compares every table and selected globals across a reload and different time partitions. Player actions run on separate copies. The observations measure two histories of the same installed world. They cannot establish an optimal balance or isolate the effect of each change.

## Installed results

Both final campaigns reached day 730. Reloads matched 29 tables on day 1 and 37 on days 365 and 730 in each campaign, plus the selected globals. The full verification run passed 3,637 tests. The separate installed cases also passed the invitation, intervention, transfer and public entry checks.

| Measure | 15 US | 16 US | 15 Ukraine | 16 Ukraine |
| --- | ---: | ---: | ---: | ---: |
| Countries with debt at day 730 | 168 | 168 | 170 | 169 |
| Country pairs at −80 or worse at day 365 | 88 | 101 | 98 | 53 |
| Country pairs at −80 or worse at day 730 | 182 | 348 | 951 | 373 |
| Active economic embargo pairs | 43 | 38 | 129 | 37 |
| Active arms embargo pairs | 22 | 35 | 83 | 37 |
| Wars observed / settled | 10 / 9 | 13 / 13 | 34 / 32 | 16 / 16 |
| Days with active wars | 507 | 299 | 479 | 407 |
| Fiscal reviews / accepted orders | 4,683 / 880 | 4,684 / 888 | 4,685 / 882 | 4,684 / 888 |
| Invitations to the player | 4 | 4 | 1 | 1 |

| Final policy, governments with debt | Primary deficit | Interest gap only | Covers expenses and interest |
| --- | ---: | ---: | ---: |
| US campaign, day 365 | 92 | 22 | 73 |
| US campaign, day 730 | 41 | 34 | 93 |
| Ukraine campaign, day 365 | 93 | 24 | 70 |
| Ukraine campaign, day 730 | 48 | 29 | 92 |

**Diplomacy and conflict.** An intermediate two-year run checked strategic interests only for the lead attacker. The largest attacking sides had 118 and 111 participants. Requiring independent interest from co-initiators removed those mass offensives. All final observed attacking sides had one member. Synthetic coverage still demonstrates voluntary coalition entry. Twelve wars in each final campaign settled after 32–33 days. The decline in extreme hostility in the Ukraine campaign did not generalize to the US campaign, where the measure deteriorated compared with Block 15.

**Choices.** The US received offers on days 1, 181, 271 and 541. Ukraine received one on day 361. Public suggestions were available on days 1, 365 and 730 in both runs. Across those samples, the US saw two distinct public options and Ukraine saw three. They were existing joinable agreements, not additional foreign initiatives. From the opening checkpoint, the US joined the Central American Common Market and Ukraine joined the European Union on separate branches. Estimated annual dues were $159.2 million and $3.3 million respectively. Both memberships survived reload. The US also accepted Canada's invitation on a year-two branch. Accepting aid at year one added about $33.33 million after 30 days against the passive timeline.

**Limits.** The policy changes did little to reduce the number of governments in debt. Distinguish the remaining primary deficits from governments whose projected cash flow already covers interest. There is still a lengthy gap between direct offers and 128 withdrawal receipts filled the retained response history in both runs. The [follow-up investigation](war_and_debt_audit.md) traces repeated short wars by the same initiators and distinguishes actual repayment from projected surpluses. Recovery beyond two years and the reasons foreign governments decline to sponsor feasible proposals remain open.
