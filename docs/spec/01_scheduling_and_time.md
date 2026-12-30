# Spec 01 — World Initialization, Time Progression & Simulation Scheduling

- **SDK Reference**: `Server/Include/sp2_world_behavior.h` (`GWorldBehavior`), `Server/Source/sp2_world_behavior.cpp` (`L1910–2017`), `sp2_cfg_server.xml`.
- **Verified Parameters**: `Starting_Year=2001`, `AI.ITERATION_PERIOD=2`, `AI.COMBAT_ITERATION_PERIOD=0.1`, `NukeSpeed=3` days, `SP2_ITERATION_STEP_DAYS=0.0705`.
- **Persistent Timers**: `m_fNextIteration`, `m_fNextNewsIteration`, `m_fNextRelationsTreatiesIteration`, `m_fLastBudgetIteration`, `m_fLastStabilityApprovalIteration`, `m_fLastNukeReadyIteration`, `m_fFrequency` (`(0..1]` year fraction).
- **Execution Order**:
  1. Clock advance (`SP2ClockSystem`).
  2. Global cadence passes (`IterateBudget`, `IterateChangingVariables`, `IterateIMF`, `IterateForElections`, `IterateTreatiesSuspension`, `IterateNuclearResearchLevel`, `ExecuteMarket`).
  3. Per-country / per-region passes (`CountryIterate`).
- **Verification**: Deterministic tick advancement, pause conservation, partition independence, and save/load timer round-trip. See [extended campaign evidence](../extended_reference.md) and [port parity audit](../port_parity_audit.md).

## Runtime Clock & Settlement Contract (`sp2.simulation.advance`)

- Use `sp2.simulation.advance(host, state, minutes)` for headless and hosted SP2 progression. Raw `Engine.step` is a low-level frame primitive and does not guarantee partition-independent day commits.
- The clock checkpoints the epoch year and fractional minute residual; continuous days derive from `total_minutes / 1440.0`. Pause ignores advancement requests, and each complete 1,440-minute block from initialization commits one day while smaller remainders persist in globals without publishing partial results.
- Virtual hourly observation points evaluate strict expired deadlines (`0.0705`-day step) independently of caller step partitioning. A full country rotation splits the batch after the final country so prior turns finish before rankings, market, IMF, and budget settle for ordinal 1 (prorated by actual elapsed cycle days divided by 365; first modeled settlement wrap occurs at absolute hour 388 / day 16.16667 on `usa_day0.gss`).
- Direct `SP2SchedulerSystem` calls retain legacy nominal and external callback modes for diagnostics. See [extended campaign evidence](../extended_reference.md) for the eight-capture day-344.25 scheduling comparison.
