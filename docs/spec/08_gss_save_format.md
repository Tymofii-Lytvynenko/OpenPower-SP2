# Spec 08 — Original SP2 Version 7 Server Save (`.gss`) Format

Retain the annual private trade activity (`REAL64`) after AMDS level
and the inflation target (`REAL32`) after current inflation. Preserve the
cached total demand between GDP and base GDP in the country table. The
resource records independently expose the live volume sum. It may differ
from the cached amount between updates. See SDK 1.5.7
`sp2_country_data_holder.cpp` lines 1827–1912 and [Spec 03](03_economy_and_budget.md).

Verified against `SDK 1.5.7/Server/Source/sp2_server.cpp` (`GServer::OnSave`), `sp2_data_access_layer.cpp` (`GDataAccessLayerServer::OnSave`), and local captured saves (`usa_day0.gss`, `usa_day15.gss`).

## Verified Sequential Layout (Little-Endian, Uncompressed)
1. **Container Header (`0..8`)**: `b"SP2\x00"` (4B), `uint32 version` (`7`, 4B).
2. **`GServer::OnSave` (`8..169`)** — **100% decoded & verified**:
   - `float64 clock`, `float64 last_speed`, `float64 game_time_days`
   - `GString server_name` (`uint32 char_len` + UTF-16LE), `int32 max_players`, `GString password`, `uint8 private`, `int32 min_ping`, `GString current_db`
   - `float64 prev_sync`, `float64 half_sec_clock`, `float64 five_sec_clock`, `float64 next_combat_time`, `int32 sub_reload_country_id`
3. **`GDataAccessLayerServer::OnSave` (`169..`)**:
   - `int64 zero_date` (`169..177`) — **decoded & verified**
   - `uint32 unit_design_count` (`177..181`, verified `1022` matching `DATABASE.GDB` `DESIGN` table) — **decoded & verified**
   - `1022 * GUnitDesign::Serialize` (`181..70439`) — **100% decoded & verified** across all 1,022 records in both `usa_day0.gss` and `usa_day15.gss`:
     - `uint32 design_id` + `GString name` + `32-byte fixed payload` (1,022 unique IDs, e.g. `(2, '4K 4FA')` .. `(1, 'personnel')`).
   - `uint32 unit_group_count` (`70439..70443`, verified `1785` in both saves) — **decoded & verified**
   - `1785 * (GUnitGroup + waypoints + GUnitGroupEx + GUnit)` (`70443..368827` in `usa_day0.gss`; `70443..368859` in `usa_day15.gss`, `+32B` for 2 moving waypoints) — **100% decoded & verified** (`9,362` units in both saves).
   - `uint32 city_count` (`3348`: 1 sentinel `0xFFFFFFFF` + `3,347` real cities, 8B each) (`368827..395615` / `368859..395647`) — **100% decoded & verified**.
   - `uint32 nb_region` (`2605`: 1 zeroed 454B sentinel + `2,605` real regions `1..2605`) — **record boundaries verified** (`395,619 .. ~1,786,000` in both saves), landing directly on `uint32 NbCountry = 194`!
     - Each real region has a 448-byte fixed prefix followed by religion and
       language maps (each a u32 count and 12 bytes per entry). The three
       owner IDs are political, original and military, followed by three
       i64 cohorts and three f32 fields for population share, infrastructure
       and telecom. Starting at byte 48, decode f64 tourism income and
       27 f64 production amounts. See SDK `sp2_region.h` lines 134–143.
       The region record retains raw output, and the country record retains
       the production multiplier. These inputs are currently import evidence.
       The runtime continues to use the national production ledger.
   - `uint32 NbCountry` (`194`) + `GCountryData::OnSave` (`1..194`) — **record boundaries verified** (`1,786,013 .. 3,274,908` in `usa_day0.gss`; `.. 3,274,964` in `usa_day15.gss`, the moving waypoints account for 32 of the 56 extra bytes).
     - Includes simple variables (`537B`), religion/language/accuracy maps, `9` internal laws, `4` status sets, `GPoliticalParty` (`29B` each), `27` resources (`16B` modifiers + `27 * 61B`), ground/sub `GNuclearMissile` (`29B` each), `GResearchInformation` (`760B`), `accuracy2`, `GCovertActionCell` (`u32 id + GString + 86B`), and `Advisor` (`13B` or `25B`).
   - Capitals, `float32[194][194]` relation table, relation history, treaties, diplomatic/embargo/economic-partnership arrays — **format verified** in `sp2_data_access_layer.cpp:2722-2755`.
     - The six v7 condition words are economic, geographic, military,
       political, relations and research. Decode indices 1, 2, 0, 3, 5, 4
       into SDK `ETreatyConditions` order once, at import. The day-zero check
       uses 218 `TREATY_CONDITION` rows matched by `TREATY_ID` for 114 treaties.
       It does not replace saved conditions from later worlds with GDB defaults.
     - After the optional eligible set comes a count and a sequence of
       `(uint32 country_id, float64 annual_cost)` pairs. Preserve precision.
       Reject repeated or out-of-range country IDs and negative or nonfinite fees.
     - Join territory names and treaty geography to GDB `REGION.REGION_ID`.
       The separate row ID diverges at the gap for unowned region 111.
       The shipped day-zero world has 2,604 owned territories.
   - After the war lists, skip one validity byte per country including
     slot zero. In the local day-zero save these 195 bytes start at
     offset 5,273,955 and precede a zero annexation count. Non-empty
     war lists still block external imports at the earlier boundary.
   - The annexation map has a u32 count followed by a u32 region key,
     u32 controller, u32 repeated region ID and f64 deadline in game days.
     Check the controller against the imported region. Keep the start
     unknown and avoid repeating the diplomatic penalty. Non-empty maps
     have synthetic coverage only. See SDK `sp2_data_access_layer.cpp`
     lines 2772–2778, `sp2_data_access_layer.h` lines 94–100,
     `golem_buffer.h` lines 283–295 and `tests/test_annexation.py`.
4. **`GWorldBehavior::OnSave`** — **full source available** in `sp2_world_behavior.cpp:4447`.
