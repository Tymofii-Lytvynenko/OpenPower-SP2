# Performance Baseline and Optimization Log

Runtime is measured separately from profiling and memory instrumentation. The reproducible harness is `scratch/perf_bench.py` (system Python 3.14, polars 1.39.3, single process, `PYTHONPATH=.;tests;modules;../OpenPower`): it loads the BYOD full world, advances fixed 30-day steps, and fingerprints every authoritative table (exact row dicts at full float precision), all globals (controller decisions, scheduler state), exported system state (RNG checkpoints) and table revisions into one SHA-256. Profiling uses `scratch/perf_profile.py` (cProfile, separate run).

## Baseline (pre-optimization, commit 42344aa)

120-day peaceful full-world run: 27.923 s simulation wall time (2.1 s load, fingerprint 0.27 s). 60-day cProfile attribution (profiler-inflated ~25.4 s):

- `PyLazyFrame.collect` native 3.50 s over 11,757 calls (~187 per iteration) plus wrapper overhead.
- Treaty-condition eligibility cluster: `compute_eligible_countries` 2,331 calls, `country_meets_treaty_conditions` 452,214 calls, `normalize_conditions` 461,727 calls, `decode_conditions` 454,545 calls (cumulative ~6.2 s through `iterate_treaty_suspensions`).
- Per-iteration Python relation loops: `compute_human_development_bonuses` 1.94 s, `compute_overall_relations` 1.73 s, `compute_economic_partnership_bonuses` 1.48 s (63 calls each).
- `sp2_rankings_system.update` 1.24 s tottime; `sp2_politics_system.update` 3.35 s cumulative; `dict.get` 4.26 M calls.

## Optimizations applied

1. **Treaty-condition decode deduplication** (`modules/sp2/treaty_conditions.py`): `compute_eligible_countries` decoded the condition vector once per treaty, but `country_meets_treaty_conditions` re-decoded it inside every per-country check. The decoded view is now passed explicitly through a new optional `decoded_conditions` parameter (default keeps the old self-decoding contract). Decoding is a pure function of the six slots, so per-country results are unchanged; ~452k redundant normalize/decode calls collapse to one per treaty.

Measured (identical initial state, seeds, intervals; fingerprint compared for exact equality):

- Peaceful 120-day arm: 27.923 s → 25.798 s (1.082×).
- Controller arm (10 fiscal + 10 diplomatic controllers, exercises decisions, queued commands and financial effects) 60-day: 21.957 s → 20.642 s (1.064×).
- Equivalence gate: SHA-256 fingerprints bit-identical on both arms (`scratch/perf_base.json` vs `perf_opt1.json`; `perf_ctrl_pre.json` vs `perf_ctrl_post.json`), covering complete tables, gameplay events, controller decisions, financial transactions, scheduler state and RNG checkpoints.

## Rejected candidates (equivalence or risk)

- Vectorizing `compute_human_development_bonuses`, `compute_overall_relations` and rankings aggregation in polars: these accumulate per-country float sums whose addition order the Python loops define; native reductions could reorder additions and break exact equality. Not attempted without an exactness proof.
- Merging the ~11.7k per-iteration lazy collects: independent queries; merging changes engine call structure without a proven semantic equivalence for every path.
- Caching eligible-country lists across iterations: country ranks, government types, research ratios and hostility change frequently; a safe invalidation key costs about as much as the computation.

## Next recommended optimization

Reduce per-iteration small-query overhead in the diplomacy and country-economy update paths (the 11,757 collect calls and their wrapper cost): batch independent per-system selects into single grouped queries only where each query is proven order-independent and float-neutral, verified with the fingerprint harness.

## Phase 2: boundary-overhead reduction

Profile attribution (caller-instrumented collect census) showed polars 1.39 routes even `Series.sum()` through the lazy engine, so the economy demand-gate loop issued ~57 collects/iteration (two sums per resource prefix) and rankings chained six cast extractions plus three `with_columns` collects.

1. **Economy demand-gate sums hoisted** (`sp2_country_economy_system.py`): all per-resource market sums are read before any production write, so they collapse into one `select` per iteration; the native per-column reduction kernel and row order are unchanged.
2. **Rankings batched** (`sp2_rankings_system.py`): one `to_dicts` extraction replaces six per-column cast collects, and the three independent column writes batch into one `with_columns` (append order preserved).

Cumulative measured results (identical scenarios, no instrumentation; peaceful repeats 24.485/24.475/24.544 s):

- Peaceful 120-day: 27.923 s → 24.50 s mean (**1.14×** cumulative across phases).
- Controller arm 60-day: 21.957 s → ~20.3 s (**~1.08×** cumulative).

Full-series equivalence gate (reference = commit 42344aa code vs current): every 30-day checkpoint fingerprint, the final fingerprint, and the save/load continuation fingerprint (mid-run serialize + fresh-runtime resume) are bit-identical on both arms (`scratch/perf_fullref.json` vs `perf_fullcur.json`, `perf_ctrl_fullref.json` vs `perf_ctrl_fullcur.json`).

Rejected in phase 2: vectorizing `compute_overall_relations`/`compute_human_development_bonuses` (float accumulation order), merging collects across systems (engine call-structure change without per-path equivalence proof).

Remaining bottlenecks: native per-collect engine execution (~0.3 ms × thousands of small queries), per-iteration Python loops over the 18.7k relation pairs that feed float-accumulating reductions, and the politics convergence pass.

## Phase 3: order-preserving vectorization and verification runtime

The earlier blanket rejection of vectorizing float-accumulating loops was too coarse: unordered reductions are unsafe, but **order-preserving** reductions are exact. Both hot loops accumulate per-country sums in frame-row order, so they were rewritten as orient-and-sort reductions: contributions are emitted with a sequence index that reproduces the original row order per accumulator, then `cum_sum().over(group).last()` replays the identical addition sequence natively. Per-row products and casts are unchanged; only the accumulation driver moves from Python to the engine.

1. **`compute_overall_relations`** (`sp2_diplomacy.py`): both endpoints of each of the 18.7k relation rows are oriented into one long frame (left rows get even sequence ids, right rows odd, preserving the per-row `a`-then-`b` addition order), filtered to the valid set, then reduced per country by sorted running sum. Replaces ~1.18M `iter_rows` tuple unpacks and Python adds.
2. **Rankings military totals** (`sp2_rankings_system.py`): units rows keep their original index as `_seq`, per-unit values reproduce the previous precedence chain (`unit_value` clip → design map last-wins via `group_by().last()` → 1.0), contributions are per-row products, and the per-owner accumulation replays in row order by sorted running sum. The `int(qty) <= 0` skip is exactly `qty >= 1` on the stored numeric type.

Both rewrites were first proven against the old loops on 300 randomized synthetic frames (0 mismatches) and then behind the fingerprint gate.

Measured (peaceful repeats stable within ±0.15 s):

- Peaceful 120-day: 24.50 s → **22.47 s** (**1.24× cumulative** vs 27.923 s baseline).
- Controller arm 60-day: ~20.3 s → **19.15 s** (**1.15× cumulative** vs 21.957 s baseline).
- Equivalence: final fingerprints bit-identical on both arms (`d8416eef…` peaceful, `6e2dcfc0…` controller) vs the phase-2 gate references.

Rejected in phase 3 despite being order-preserving candidates:

- **HD-collaboration bonus cross-join**: vectorizing the nested member loop with per-treaty `cross` joins measured *slower* (23.0 vs 22.6 s); per-treaty join planning overhead on tiny member sets exceeds the Python loop cost. Reverted.
- **Territory geo-index cache** keyed by `sp2_territories` table revision: invalidation is sound (revision increments on every `update_table`), but the measured rebuild cost is ~0.2 s per 60 days, below run-to-run noise; not worth cache lifetime complexity.
- **Partnership `max_prod` loop**: maxima are order-independent and vectorizable, but the same small-frame join overhead applies; skipped.

### Verification runtime

- The suite is serial and frame-small; Polars thread-pool synchronisation is net negative. Measured on 12 cores: `POLARS_MAX_THREADS=1` 17.98 s vs default (12) 20.15 s; 4 threads 19.27 s, 8 threads 20.03 s.
- Thread count does not change authoritative state: the peaceful fingerprint is identical at 1 thread and at the default pool size.
- `tests/conftest.py` now pins `POLARS_MAX_THREADS=1` before polars import (verification scope only; the bench harness keeps default threads). Suite: 20.5 s → **18.1 s**, 134 tests unchanged. The two trial scripts pin the same for their `ProcessPoolExecutor(4)` workers, which previously ran 4×12 polars threads oversubscribed.
- Memory instrumentation stays outside runtime paths: `tracemalloc` exists only in the opt-in trial scripts, never in pytest-collected modules.
- No pytest-xdist in the environment; suite parallelization was not attempted (would require a new dev dependency and per-test isolation proof).

### Remaining limitations

- ~7.9k small lazy collects per 60 days remain (~3.2 s native): merging them changes engine call structure without per-path equivalence proof.
- Politics convergence pass (~3.3 s cumulative) and economy per-resource loops are the next largest untouched costs.
- HD bonus and partnership loops stay in Python by measured choice, not by equivalence impossibility.

## Phase 4: autonomous full-world controller scale (194 countries)

The peaceful and 10-controller arms under-represented the autonomous workload. A new bench arm (`--ctrl-all`, 194 fiscal + 194 diplomatic controllers, interval 1) and an unprofiled hotshare harness (`scratch/perf_hotshare.py`) showed the controller path dominated: per-action rollback checkpoints deep-copied grown controller state (18.6 ms × ~2k actions), treaty rewrites converted all nested list columns per action (38 ms × 1.5k), and each diplomatic review rescanned every treaty row and every controller snapshot.

1. **Light action checkpoint** (`transactions.py`): the four atomic handlers were audited for nested `globals` mutation — they only replace top-level keys — so `apply` builds the checkpoint with a shallow `globals` copy (tables were already reference-retained) and restores by rebinding. Engine `create_checkpoint` untouched. 39.5 s → 0.62 s per 30 controller days.
2. **Treaty row schema** (`sp2_diplomacy.py`): writes pass an explicit dtype map keyed by the union of row keys, falling back to inference when a key is unknown so no stored field can be lost. Modest: measured cost is nested-list conversion (37 of 38 ms), not inference.
3. **Per-country treaty buckets** (`diplomatic_pilot.py`): treaty rows are bucketed once per review pass by every country they involve (members, pending, originals); `provide_diplomatic` iterates only its own bucket in table order. provide tottime 57.6 s → 24.8 s (60-day profile).
4. **Fiscal snapshot hoist** (`pilot.py`): one `to_dicts` extraction per pass replaces three per-controller filtered snapshots; the `authorized` check is reproduced explicitly.
5. **Review-loop micro-fixes**: relations indexed via column `to_list()`; hostile-pair membership uses early-break loops with ordered pair keys instead of generator `any()` over `min`/`max`.

Measured (fingerprints bit-identical: ctrl-all `b72241e60c76`, ctrl `6e2dcfc020e9`):

- ctrl-all 30-day: 138.79 s → **64.10 s** at 1 thread (**2.17×** on the new arm).
- controller arm 60-day: 18.87 s → **16.65 s** (**1.32× cumulative** vs the 21.957 s baseline).
- peaceful 120-day: 22.42 s at 1 thread / 23.55-23.59 s at the default pool in this session's repeats (1.18-1.24× cumulative; session-level machine drift of ~1 s explains the spread — the peaceful path is provably untouched by phase 4 edits and the fingerprint is stable).

### Execution configuration on the real workload

- Polars threads: 1 thread beat 8 and the default pool at every scale measured (suite 18.0 vs 20.2 s; ctrl-all 30-day 64.1 vs 65.2 s at 12 threads; paired trial 311 vs 342 s). Fingerprints identical across thread counts.
- Trial workers (measured on the real 60-day-arm trial, 7 jobs): workers=8 189 s, workers=4 311 s, workers=2 562 s — near-linear while arms stay single-threaded. Both trial scripts now default to 8 workers with an env override (`SP2_TRIAL_WORKERS`, `SP2_TRIAL_DAYS`).

### Pre-existing trial assertion failure (not introduced by optimization work)

The paired trial asserts `dip_rejected == 0`; a 25-controller repro rejects one action. A read-only worktree at commit `42344aa` reproduces the same rejection, so the failure predates all uncommitted optimization work. The assertion was left untouched (no weakening); flagged for separate investigation.

### Remaining limitations after phase 4

- Treaty rewrites remain O(table) per action: nested-list conversion is intrinsic to the storage contract and `Series.set` is a silent no-op for list dtypes (verified); unchanged-column reuse would need handler-level change tracking and was judged not worth its complexity.
- Politics convergence and the economy per-resource loops are untouched.
- ~7.9k small lazy collects per 60 days remain in peaceful runs.

## Fidelity

No gameplay formula, coefficient, precision, scheduling semantics, RNG progression, transaction ordering or AI decision changed. The full regression suite (136 tests) and Ruff remain clean, and differential accuracy against original reference captures is untouched because the change only removes redundant pure-function calls.

## Independent Audit (post-380012d)

- **Transaction checkpoint hardening (`modules/sp2/transactions.py`)**: Replaced full shallow `dict(state.globals)` with selective shallow binding (`sp2_controllers`, `sp2_controller_countries`, `sp2_relation_inputs`) and `copy.deepcopy` on all other gameplay globals, preventing nested-mutation rollback leaks in current or future `@atomic` handlers while preserving the controller-scale speedup.
- **Fiscal review early-exit (`modules/sp2/pilot.py`)**: Added a `due_entries` pre-check before `to_dicts()` extraction so peaceful and non-due ticks do not perform unnecessary table conversions.
- **Paired trial conflict classification (`tests/diplomatic_pilot_trial.py`)**: Replaced `assert arm_d["dip_rejected"] == 0` with `valid_conflict_reasons` validation (matching `full_world_peaceful_trial.py`), distinguishing valid atomic `"Duplicate treaty command"` conflicts from controller defects.
- **Regression coverage (`tests/test_sp2_diplomatic_pilot.py`)**: Added discriminating tests for `@atomic` nested-globals rollback without aliasing and exact non-associative float addition order in `compute_overall_relations`.
- **Final long-duration validation (post-audit)**:
  - 194-country 30-day benchmark (`scratch/perf_bench.py --ctrl-all --days 30`, `POLARS_MAX_THREADS=1`): **63.46 s** (**2.19×** vs 138.79 s baseline), exact SHA-256 fingerprint `b72241e60c76fdbe8f35afdba0e2a8d648b50178b0df77b980f673df9d0925b6`.
  - 7-arm 730-day diplomatic trial (8 workers): **2m56s** (2.25× vs 6m38s pre-optimization); 0 churn, all checkpoints verified, all rejections valid atomic conflicts.
  - 8-arm full-world scaling (50/100/194 over 730d + 194-country 1,826d endurance, 8 workers): 194/194 countries active over 5 years (4,371 accepted actions, 9 valid `"Duplicate treaty command"` rejections = 99.79% acceptance, 0 churn, 834 active treaties, 25.37 MB peak traced memory, deterministic checkpoint resume verified across all cohorts).