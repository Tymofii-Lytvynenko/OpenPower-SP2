# Free Play gameplay audit · 14.5

This is the baseline at SP2 commit `5617767`. The current runner also exercises Ukraine. See the [Block 15 comparison](strategic_free_play.md) for the revised rules.

## Question and scope

Can foreign governments create consequential situations for a human player over two years? The US stayed under manual control with 193 foreign administrations enabled. The main timeline used no player policy changes, war orders or diplomatic replies. Separate copies exercised three decisions. The audit leaves game rules, thresholds, localization and rendering unchanged.

From the SP2 root with a local installation, run the following in PowerShell.

```powershell
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -qs tests/production_gameplay_audit.py
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -q tests/test_gameplay_observations.py
```

The [scenario](../tests/production_gameplay_audit.py) writes daily observations to a temporary profile. The [counter](../tests/gameplay_observations.py) counts distinct treaty IDs absent at launch, one war per war ID, one regional event per hour, region and type, and one territorial change per sequence. The gap metric counts days with no **new** invitation, even while an older invitation remains open. Duration uses the first daily observation of declaration and settlement. Day 0 is the opening state.

## Results

**The world reacts to player decisions, but autonomous diplomacy is heavily skewed toward embargoes.** Of 428 newly observed treaty IDs, 384 were weapon embargoes and 25 economic embargoes. The other 19 were nine human development agreements, nine aid offers or requests and one economic partnership. These are records, including pending offers. They do not measure unique diplomatic choices.

| Metric | Day 365 | Day 730 |
| --- | ---: | ---: |
| Cumulative foreign fiscal reviews | 2,351 | 4,684 |
| Accepted fiscal orders | 521 | 914 |
| Distinct wars observed | 6 | 18 |
| Settled wars | 5 | 17 |
| Days with one or more active wars | 142 | 390 |
| Territorial control changes | 2 | 8 |
| Election results retained | 4 | 44 |
| Regional events | 11 | 24 |
| Active economic embargo pairs | 166 | 385 |
| Active weapon embargo pairs | 84 | 384 |
| Invitations to the player | 2 | 3 |

- **Diplomacy.** There was one economic embargo pair and no weapon embargo at launch. A treaty can have several issuers. By day 730, 192 of 193 foreign governments each had two distinct targets in each category, the per-issuer cap. The US retained its one imported economic embargo. A single target, country 183, faced economic embargoes from 171 issuers. Review the [choice and renewal rules](../modules/sp2/treaty_initiatives.py#L441) and relationship trajectories before changing thresholds.
- **Player contact.** Kuwait proposed human development cooperation on day 1, Taiwan offered aid on day 181 and Luxembourg proposed an economic partnership on day 451. All three remained pending at the end. The last 279 days brought no new invitation. This does not count public initiatives a player could start.
- **Conflict.** Sixteen of the 17 completed wars lasted 32 or 33 days by daily samples. One lasted 117 days. A further war was still active. No war automatically enrolled the player. Coalition members can produce multiple declaration notices for one war. The 21 declarations in the day-365 feed represented six wars. The 31-day consent rule is a plausible contributor to clustering, not proof of its sole cause.
- **Fiscal policy.** Foreign controllers recorded 3,770 reviews without a choice and 914 accepted orders, with zero rejected orders. Over the two years the passive US treasury moved from approximately −862 billion to −2,051 billion. This run does not isolate the causes of that change.
- **Crises.** The 24 regional events affected 23 countries. The ten adverse events comprised three economic depressions, three poor harvests, a livestock epidemic, a flood, a hurricane and an avalanche. The two US events were wealth discoveries. The run demonstrates external shocks but does not test a direct US disaster response.

## What the player can change

| Decision | Observed result |
| --- | --- |
| Open Kuwait’s day-one invitation in Mail, accept or reject in Treaty Details | Both responses cleared the invitation. Only acceptance activated the agreement. After saving, loading and advancing one day, Kuwait’s human development bonus was 0.0297654 with acceptance and 0.0295447 with rejection. |
| Join the defenders in the first foreign war | The untouched US remained neutral. On a separate day-104 replay the War List action added country 184 to the defending side alongside 131 and set its war flag. This proves entry, without predicting the outcome of intervention. |
| Accept Taiwan’s day-181 aid offer on day 365 | The offer was still actionable after 184 days. Cash did not immediately change. On day 395, the alternative branch had about 33.34 million more in treasury than the unanswered branch. This is the branch difference including subsequent settlements. |

The command handlers used synthetic UI input against installed-world data and real interactive session receipts. The observers ran in stages. The war branch replayed from the invitation save and matched the original day-104 war table and fiscal counters before joining. The main session and response branches were verified separately. No native pointer or visual validation is implied.

## Findings and priorities

1. **Show consequential changes to the player.** Day 365 had 14 sellers blocked by weapon trade embargoes against the US. Mail contained 128 treaty withdrawals and two invitations. Neither Mail nor the Event Feed mentioned an embargo in that snapshot. At day 730 there were still 14 blocked sellers, 128 withdrawal notices and three invitations, with zero embargo mentions in either list. [Seller checks](../modules/sp2/systems/sp2_production_and_market.py#L145) enforce the restriction. [Mail](../modules/sp2/service_records.py#L132) and the [feed](../modules/sp2/service_records.py#L563) expose invitations and withdrawals. Prioritize grouped restrictions with the issuer, affected activity and a link to treaty details. Preserve individual entries in history. An acceptance test should follow imposition, reload, withdrawal and restored purchase eligibility.
2. **Make alternatives and consequences visible.** The invitation tests show a real choice between cooperation and refusal, including delayed fiscal effects. Show which side pays, which receives, expected timing where known and why a response is unavailable. Keep actions optional. Check an offer from delivery through settlement and reloading without duplicating it.
3. **Investigate repeated strategic patterns before changing policy.** [Weapon embargo selection](../modules/sp2/treaty_initiatives.py#L489) picks an eligible hostile relationship at or below −80 with a cap per initiator. [War initiation](../modules/sp2/conflict_review.py#L106) excludes all prior opposing pairs still in history. [Offensive objectives](../modules/sp2/land_objectives.py#L22) restrict advances to initial attackers against the primary defender. [Peace reviews](../modules/sp2/war_positions.py#L217) block early attacker consent for 31 days, then evaluate strength, finances and stability. These are design constraints. A second country and another starting world would help separate repeated policy effects from the opening relationships.

## Limits

This is one installed starting world with one passive human country. A negative balance alone does not establish a crisis. A review alone does not establish a decision. Invitations omit other opportunities such as joining wars, trading or acting on public information. Daily observations can miss changes reversed within the day. Retained notices are bounded and older messages can disappear. These measurements support prioritization, without establishing perceived enjoyment or the right balance for all countries.
