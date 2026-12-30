# Spec 02 — Demographics, Infrastructure & Telecommunications

## Recruitment allowance

Start with the saved allowance for each political owner. Each scheduled
region contributes its new working-age residents from aging, less deaths
in that cohort and transitions into the oldest cohort. Convert the signed
difference to REAL32, multiply by 0.75 in REAL32 and truncate toward zero
in that region before adding the results. Births and migration do not
enter this calculation. See SDK 1.5.7 `sp2_world_behavior.cpp` lines
253–255 and `sp2_constants.h` line 851. The underlying cohort transfers
still use the deterministic whole-person approximation.

The SDK interface declares the setter without its implementation. Use a
local floor of zero after summing the national change. Keep absent and
null allowances unknown. Never infer a reserve from total adult counts.
Direct enrollment, release and [civilian losses](05_military_and_covert.md#population-changes-outside-the-daily-update)
are separate changes to the same saved field.

Run `python -m pytest -qs tests/production_population_changes.py` to
compare the contribution of every region against a scalar calculation
on the installed world. A controlled 14-day interval with immigration
and emigration set to zero isolates aging and mortality. This fixture
does not replay the complete original 14-day timeline.

## Scheduled national indicators

Read both regional population maps from the save. Apply the previous
national shares to the natural change and movement of locally present
groups. A prohibited group receives no direct immigration allocation
and its emigration weight is multiplied by ten, bounded by population
and remaining departures. Annual conversion rates are 5% for religion
and 10% for language, toward the largest legal local group. Truncate
to whole people. Assign rounding residuals to the largest group and
cap deductions to prevent negative counts. Rebuild national totals by
political owner, including after territorial transfers. Earlier native
checkpoints lacking group maps keep the cohort-only path.
See SDK `sp2_world_behavior.cpp` lines 310–565 and
`tests/test_regional_population.py`.

After the regional pass, sum all three cohorts by political owner. For
controlled population, include only regions whose military and political
owners agree. Keep each region's pre-update population until its cohort
and migration changes have completed. Multiply its 27 raw production
values by the single-precision ratio `1 + (new - old) / old` if the
ratio is below one. A zero opening population gives a zero ratio.
Apply the loss once before tourism. Occupation alone does not destroy
raw production. Older checkpoints without regional output retain the
controlled-population approximation. See SDK `sp2_world_behavior.cpp`
lines 1636–1674 and [economic synchronization](03_economy_and_budget.md).

Weight infrastructure and telecom by each region's share of the entire
political population in region ID order. Occupied regions still count
for these two indicators. A zero population contributes zero weight.
An incomplete cohort set cannot replace a national total.
See SDK 1.5.7 `sp2_country_data_holder.cpp` lines 120–233,
`tests/test_country_indicators.py` and `tests/production_economy.py`.

- **SDK Reference**: `GWorldBehavior::Iterate_Population`, `Iterate_Telecom_Level`, `Iterate_Infrastructure`, `Iterate_Tourism`.
- **Source Tables**: `REGION` (2,604 rows), `LANGUAGE` (245), `LANGUAGES` (8,251), `LANGUAGES_STATUS` (161), `RELIGION` (77), `RELIGIONS` (8,587), `RELIGIONS_STATUS` (40).
- **Dependencies**: Spec 01 (Clock), Geography (`sp2_territories`, `sp2_countries`).
- **Verification**: Population conservation across regions, language/religion share bounds `[0, 1]`, non-negative telecom/infrastructure levels.
