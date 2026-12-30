"""Modular decoder for all 194 GCountryData::OnSave records in SP2 version 7 .gss saves.

Verified byte-for-byte against SDK 1.5.7 (Server/Source/sp2_country_data_holder.cpp:1816-2060)
and local Steam SP2 v1.5.7 saves (usa_day0.gss, usa_day15.gss, end_offset=3,274,908).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

import polars as pl

from sp2_importer.save_importer import GolemBufferReader


@dataclass(frozen=True, slots=True)
class SP2MissileSaveRecord:
    missile_id: int
    design_id: int
    country_id: int
    quantity: int
    from_sub: bool
    sub_id: int


# The v7 stream places the design before the owner, unlike the declaration
# in SDK sp2_nuclear_missile.h. Skip the two position floats for the roster.
_MISSILE = struct.Struct("<IIII8xBI")


def _read_missiles(
    reader: GolemBufferReader, owner: int, *, submarine: bool
) -> tuple[SP2MissileSaveRecord, ...]:
    block = reader.read_bytes(reader.read_u32() * _MISSILE.size)
    records = []
    for mid, design, cid, qty, flag, sub_id in _MISSILE.iter_unpack(block):
        if (
            cid != owner or not mid or not design or not qty
            or flag != int(submarine) or bool(sub_id) != submarine
        ):
            raise ValueError(f"Invalid missile roster for country {owner}")
        records.append(SP2MissileSaveRecord(mid, design, cid, qty, submarine, sub_id))
    return tuple(records)


@dataclass(frozen=True)
class SP2CovertCellSaveRecord:
    """Decoded GCovertActionCell record from GCountryData::OnSave."""

    cell_id: int
    name: str
    name_id: int
    experience_level: float
    owner_id: int
    assigned_country: int
    actual_state: int


@dataclass(frozen=True)
class SP2PartySaveRecord:
    party_id: int
    country_id: int
    name_id: int
    status: int  # 1 = legal, 2 = banned
    percentage: float
    political_ideology: float
    gvt_type: int
    in_power: bool


@dataclass(frozen=True)
class SP2CountrySaveRecord:
    country_id: int
    activated: bool
    interest_level: float
    personal_income_tax: float
    monetary_supply_amount: float
    mili_manpower_available: int
    accept_foreign_order: bool
    nuclear_ready: float
    martial_law: bool
    gvt_type: int
    inflation_level: float
    budget_revenue_tax: float
    budget_revenue_trade: float
    budget_revenue_imf: float
    budget_revenue_tourism: float
    budget_expense_security: float
    budget_expense_diplomacy: float
    budget_expense_imports: float
    budget_expense_unit_upkeep: float
    budget_expense_corruption: float
    budget_expense_ratio_infra: float
    budget_expense_ratio_telecom: float
    budget_expense_ratio_education: float
    budget_expense_ratio_environ: float
    budget_expense_ratio_healthcare: float
    budget_expense_ratio_government: float
    budget_expense_ratio_propaganda: float
    birth_rate: float
    death_rate: float
    pop_15_65_unemployed: float
    pop_in_poverty: float
    gvt_approval: float
    gvt_approval_expected: float
    gvt_stability: float
    gvt_stability_expected: float
    human_development: float
    corruption_level: float
    corruption_level_expected: float
    pop_political_ideology: float
    country_political_ideology: float
    country_economic_model: float
    emigration_closed: bool
    immigration_closed: bool
    emigration_level: float
    immigration_level: float
    global_tax_mod: float
    ai_hierarchical_distance: float
    ai_male_female: float
    ai_individualism: float
    economic_health: float
    freedom_of_speech: bool
    freedom_of_demonstration: bool
    child_labor: bool
    next_election: int
    leader_party_id: int
    party_count: int
    max_religion_pct: float
    max_language_pct: float
    politic_rank: int
    economic_rank: int
    military_rank: int
    politic_strength: float
    economic_strength: float
    military_strength: float
    area_total: float
    gdp_value_base: float
    telecom_level_expected: float
    infrastructure_expected: float
    last_iteration: float
    pop_15: int
    pop_15_65: int
    pop_65: int
    gdp_value: float
    demand_total: float
    budget_revenues: float
    budget_expenses: float
    population: int
    pop_political_control: int
    resource_production_total: float
    resource_demand_total: float
    resource_import_total: float
    resource_export_total: float
    demand_factor: float = 1.0
    budget_expense_ratio_imf: float = 0.0
    budget_expense_ratio_research: float = 0.0
    budget_expense_ratio_tourism: float = 0.0
    desired_trade: tuple[tuple[float, float], ...] = ()
    research: tuple[float, ...] = ()
    resource_gdp: tuple[float, ...] = ()
    resource_flags: tuple[int, ...] = ()
    resources: tuple[
        tuple[int, float, float, float, float, float, float, bool], ...
    ] = ()
    parties: tuple[SP2PartySaveRecord, ...] = ()
    internal_laws: tuple[bool, ...] = (False,) * 9
    political_pressure: float | None = None
    climate_stid: int | None = None
    amds_level: float | None = None
    area_water: float | None = None
    area_land: float | None = None
    arable_land: float | None = None
    forest_land: float | None = None
    parks_land: float | None = None
    unused_land: float | None = None
    telecom_level: float | None = None
    infrastructure: float | None = None
    language_populations: tuple[int, ...] = ()
    religion_populations: tuple[int, ...] = ()
    official_language_ids: tuple[int, ...] = ()
    official_religion_ids: tuple[int, ...] = ()
    religion_ids: tuple[int, ...] = ()
    language_ids: tuple[int, ...] = ()
    illegal_language_ids: tuple[int, ...] = ()
    illegal_religion_ids: tuple[int, ...] = ()
    covert_cells: tuple[SP2CovertCellSaveRecord, ...] = ()
    economic_activity: float | None = None
    inflation_expected: float | None = None
    production_factor: float | None = None
    gdp_growth: float | None = None
    missiles: tuple[SP2MissileSaveRecord, ...] = ()


def _read_i16(r: GolemBufferReader) -> int:
    return int(struct.unpack("<h", r.read_bytes(2))[0])


def _read_f32(r: GolemBufferReader) -> float:
    return float(struct.unpack("<f", r.read_bytes(4))[0])


def parse_countries(
    data: bytes,
    start_offset: int,
    nb_country: int,
) -> tuple[list[SP2CountrySaveRecord], int]:
    """Sequentially decode all `nb_country` (194) GCountryData::OnSave records."""
    r = GolemBufferReader(data, offset=start_offset)
    countries: list[SP2CountrySaveRecord] = []

    for expected_cid in range(1, nb_country + 1):
        cid = _read_i16(r)
        act = r.read_bool()
        if cid != expected_cid:
            raise ValueError(
                f"Expected country_id={expected_cid}, got {cid} at offset {r.pos - 3}."
            )
        if not act:
            countries.append(
                SP2CountrySaveRecord(
                    country_id=cid,
                    activated=False,
                    interest_level=0.0,
                    personal_income_tax=0.0,
                    monetary_supply_amount=0.0,
                    mili_manpower_available=0,
                    accept_foreign_order=False,
                    nuclear_ready=-1.0,
                    martial_law=False,
                    gvt_type=0,
                    inflation_level=0.0,
                    budget_revenue_tax=0.0,
                    budget_revenue_trade=0.0,
                    budget_revenue_imf=0.0,
                    budget_revenue_tourism=0.0,
                    budget_expense_security=0.0,
                    budget_expense_diplomacy=0.0,
                    budget_expense_imports=0.0,
                    budget_expense_unit_upkeep=0.0,
                    budget_expense_corruption=0.0,
                    budget_expense_ratio_infra=0.0,
                    budget_expense_ratio_telecom=0.0,
                    budget_expense_ratio_education=0.0,
                    budget_expense_ratio_environ=0.0,
                    budget_expense_ratio_healthcare=0.0,
                    budget_expense_ratio_government=0.0,
                    budget_expense_ratio_propaganda=0.0,
                    birth_rate=0.0,
                    death_rate=0.0,
                    pop_15_65_unemployed=0.0,
                    pop_in_poverty=0.0,
                    gvt_approval=0.0,
                    gvt_approval_expected=0.0,
                    gvt_stability=0.0,
                    gvt_stability_expected=0.0,
                    human_development=0.0,
                    corruption_level=0.0,
                    corruption_level_expected=0.0,
                    pop_political_ideology=0.0,
                    country_political_ideology=0.0,
                    country_economic_model=0.0,
                    emigration_closed=False,
                    immigration_closed=False,
                    emigration_level=0.0,
                    immigration_level=0.0,
                    global_tax_mod=0.0,
                    ai_hierarchical_distance=0.5,
                    ai_male_female=0.5,
                    ai_individualism=0.5,
                    economic_health=0.0,
                    freedom_of_speech=False,
                    freedom_of_demonstration=False,
                    child_labor=False,
                    next_election=0,
                    leader_party_id=0,
                    party_count=0,
                    max_religion_pct=1.0,
                    max_language_pct=1.0,
                    politic_rank=0,
                    economic_rank=0,
                    military_rank=0,
                    politic_strength=0.0,
                    economic_strength=0.0,
                    military_strength=0.0,
                    area_total=0.0,
                    gdp_value_base=0.0,
                    telecom_level_expected=0.0,
                    infrastructure_expected=0.0,
                    last_iteration=0.0,
                    pop_15=0,
                    pop_15_65=0,
                    pop_65=0,
                    gdp_value=0.0,
                    demand_total=0.0,
                    budget_revenues=0.0,
                    budget_expenses=0.0,
                    population=0,
                    pop_political_control=0,
                    resource_production_total=0.0,
                    resource_demand_total=0.0,
                    resource_import_total=0.0,
                    resource_export_total=0.0,
                )
            )
            continue

        interest = _read_f32(r)
        pit = r.read_f64()
        money = r.read_f64()
        manpower = r.read_i64()
        accept_foreign_order = r.read_bool()
        nuclear_ready = _read_f32(r)
        martial_law = r.read_bool()
        r.read_i32()  # suffrage
        emig_closed = r.read_bool()
        immig_closed = r.read_bool()
        gvt_type = r.read_i32()
        inflation = _read_f32(r)
        inflation_expected = _read_f32(r)
        rev_tax = r.read_f64()
        rev_trade = r.read_f64()
        rev_imf = r.read_f64()
        rev_tour = r.read_f64()
        exp_sec = r.read_f64()
        ratio_research = r.read_f64()
        ratio_tourism = r.read_f64()
        ratio_infra = r.read_f64()
        ratio_prop = r.read_f64()
        ratio_imf = r.read_f64()
        ratio_gov = r.read_f64()
        exp_dip = r.read_f64()
        exp_imp = r.read_f64()
        ratio_hc = r.read_f64()
        ratio_edu = r.read_f64()
        exp_upkeep = r.read_f64()
        exp_corr = r.read_f64()
        ratio_env = r.read_f64()
        ratio_telecom = r.read_f64()
        pop_ideo = _read_f32(r)
        tel_exp = _read_f32(r)
        gvt_appr = _read_f32(r)
        infra_exp = _read_f32(r)
        birth = _read_f32(r)
        death = _read_f32(r)
        unemp = _read_f32(r)
        pop_pov = _read_f32(r)
        gvt_stab = _read_f32(r)
        stab_exp = _read_f32(r)
        hdi = _read_f32(r)
        corr = _read_f32(r)
        corr_exp = _read_f32(r)
        amds_level = _read_f32(r)
        economic_activity = r.read_f64()
        r.read_bytes(2 * 4)  # pop_econ_model, party
        emig = _read_f32(r)
        _read_f32(r)  # emig_expected
        immig = _read_f32(r)
        gtax_mod = _read_f32(r)
        ai_hier = _read_f32(r)
        ai_mf = _read_f32(r)
        ai_ind = _read_f32(r)
        r.read_bytes(3 * 4)  # cgroup, birth_e, death_e
        econ_health = _read_f32(r)
        next_elec = r.read_i64()
        _read_f32(r)  # reload_nuclear_submarines_clock
        last_iter = r.read_f64()
        political_pressure, climate_stid, _ = struct.unpack("<fii", r.read_bytes(12))
        pol_rank, econ_rank, mil_rank = struct.unpack("<hhh", r.read_bytes(6))
        pol_str, econ_str, mil_str = struct.unpack("<fff", r.read_bytes(12))
        p15 = r.read_i64()
        p1565 = r.read_i64()
        p65 = r.read_i64()
        telecom_level = _read_f32(r)
        appr_exp = _read_f32(r)
        infrastructure = _read_f32(r)
        gdp = r.read_f64()
        dem_total = r.read_f64()
        gdp_base = r.read_f64()
        # SDK sp2_country_data_holder.cpp:2167–2172 stores the last annualized
        # change separately from GDP. An opening snapshot has no prior GDP.
        r.read_bytes(2 * 4)  # overall diplomatic relations and national security
        gdp_growth = _read_f32(r)
        brevs = r.read_f64()
        bexps = r.read_f64()
        pop = r.read_i64()
        pop_pol_ctrl = r.read_i64()
        r.read_f64()  # propaganda_level
        area_tot = _read_f32(r)
        area_water, area_land, arable_land, forest_land, parks_land, unused_land = (
            struct.unpack("<6f", r.read_bytes(24))
        )
        r.read_bytes(16)  # Elevation and coastline fields precede political ideology.
        c_pol_ideo = _read_f32(r)
        c_econ_model = _read_f32(r)

        # Maps, laws, status sets, parties
        rc = r.read_u32()
        rel_pops: list[int] = []
        rel_ids: list[int] = []
        for _ in range(rc):
            rid, rpop = struct.unpack("<iq", r.read_bytes(12))
            rel_ids.append(int(rid))
            rel_pops.append(max(0, int(rpop)))
        rel_tot = sum(rel_pops)
        max_rel_pct = (max(rel_pops) / rel_tot) if rel_tot > 0 else 1.0

        lc = r.read_u32()
        lang_pops: list[int] = []
        lang_ids: list[int] = []
        for _ in range(lc):
            lid, lpop = struct.unpack("<iq", r.read_bytes(12))
            lang_ids.append(int(lid))
            lang_pops.append(max(0, int(lpop)))
        lang_tot = sum(lang_pops)
        max_lang_pct = (max(lang_pops) / lang_tot) if lang_tot > 0 else 1.0
        ac = r.read_u32()
        r.read_bytes(ac * 8)
        laws = r.read_bytes(
            9
        )  # 9 internal laws: 0=FreedomOfSpeech, 1=FreedomOfDemonstration, 6=ChildLabor
        internal_laws_tuple = tuple(b != 0 for b in laws)
        freedom_speech = laws[0] != 0
        freedom_demo = laws[1] != 0
        child_labor = laws[6] != 0
        # 4 status sets (GCountryData::OnSave L1947-1976): illegal_lang, official_lang, illegal_rel, official_rel
        status_sets: list[tuple[int, ...]] = []
        for _ in range(4):
            sc = r.read_u32()
            status_sets.append(tuple(r.read_i32() for _ in range(sc)))
        illegal_langs = status_sets[0]
        illegal_rels = status_sets[2]
        pc = r.read_u32()
        party_rows: list[SP2PartySaveRecord] = []
        leader_pid = 0
        leader_ideo = c_pol_ideo
        for _ in range(pc):
            p_id, p_cid, p_name_id, p_status, p_pct, p_ideo, p_gvt, p_in_power = (
                struct.unpack("<iiiiffiB", r.read_bytes(29))
            )
            rec = SP2PartySaveRecord(
                party_id=p_id,
                country_id=p_cid,
                name_id=p_name_id,
                status=p_status,
                percentage=float(p_pct),
                political_ideology=float(p_ideo),
                gvt_type=p_gvt,
                in_power=bool(p_in_power),
            )
            party_rows.append(rec)
            if rec.in_power and rec.gvt_type == gvt_type:
                leader_pid = rec.party_id
                leader_ideo = rec.political_ideology
        if leader_pid == 0:
            for rec in party_rows:
                if rec.in_power:
                    leader_pid = rec.party_id
                    leader_ideo = rec.political_ideology
                    break
        effective_c_pol_ideo = leader_ideo if c_pol_ideo == 0.0 else c_pol_ideo

        # 27 Resources (2 * f64 modifiers + 27 * 61B)
        # SDK CountryDataHolder stores unmodified quantities. Skipping these
        # multipliers overstated demand for some governments and understated
        # it for others. Convert once before market and funding consumers.
        production_factor, demand_factor = struct.unpack("<dd", r.read_bytes(16))
        prod_tot = 0.0
        dem_tot_r = 0.0
        imp_tot = 0.0
        exp_tot = 0.0
        res_rows: list[tuple[int, float, float, float, float, float, float, bool]] = []
        desired = []
        flags = []
        gdp_shares = []
        for res_idx in range(27):
            r_prod, r_dem, r_sh, _r_gdp, r_tax, r_imp, _r_impd, r_exp, _r_expd, r_fl = (
                struct.unpack("<ddfffddddB", r.read_bytes(61))
            )
            desired.append((_r_impd, _r_expd))
            flags.append(r_fl)
            gdp_shares.append(_r_gdp)
            r_prod *= production_factor
            r_dem *= demand_factor
            prod_tot += r_prod
            dem_tot_r += r_dem
            imp_tot += r_imp
            exp_tot += r_exp
            # SDK sp2_country_data_holder.h L146-148: bit 0 (1) = GvtControlled, bit 1 (2) = Legal, bit 2 (4) = MeetsConsumption.
            res_rows.append(
                (res_idx, r_prod, r_dem, r_imp, r_exp, r_sh, r_tax, (r_fl & 1) != 0)
            )

        missiles = _read_missiles(r, cid, submarine=False) + _read_missiles(
            r, cid, submarine=True
        )
        # SDK GResearchInformation::OnSave interleaves REAL64 allocations
        # and REAL32 levels, including the otherwise unused infantry category.
        research = struct.unpack("<4d" + "df" * 60 + "d", r.read_bytes(760))
        ac2 = r.read_u32()
        r.read_bytes(ac2 * 8)
        cc = r.read_u32()
        covert_cells: list[SP2CovertCellSaveRecord] = []
        for _ in range(cc):
            c_id = r.read_u32()
            c_name = r.read_gstring().strip()
            c_tail = r.read_bytes(86)
            c_name_id = int(struct.unpack_from("<i", c_tail, 0)[0])
            c_exp = float(struct.unpack_from("<f", c_tail, 4)[0])
            c_owner, c_assigned = struct.unpack_from("<HH", c_tail, 12)
            c_state = int(c_tail[21])
            covert_cells.append(
                SP2CovertCellSaveRecord(
                    cell_id=c_id,
                    name=c_name,
                    name_id=c_name_id,
                    experience_level=c_exp,
                    owner_id=int(c_owner) if c_owner > 0 else cid,
                    assigned_country=int(c_assigned) if c_assigned > 0 else cid,
                    actual_state=c_state,
                )
            )
        r.read_bytes(12)
        if r.read_bool():
            r.read_bytes(12)

        countries.append(
            SP2CountrySaveRecord(
                country_id=cid,
                activated=True,
                interest_level=interest,
                personal_income_tax=pit,
                monetary_supply_amount=money,
                mili_manpower_available=manpower,
                accept_foreign_order=accept_foreign_order,
                nuclear_ready=nuclear_ready,
                martial_law=martial_law,
                gvt_type=gvt_type,
                inflation_level=inflation,
                inflation_expected=inflation_expected,
                budget_revenue_tax=rev_tax,
                budget_revenue_trade=rev_trade,
                budget_revenue_imf=rev_imf,
                budget_revenue_tourism=rev_tour,
                budget_expense_security=exp_sec,
                budget_expense_diplomacy=exp_dip,
                budget_expense_imports=exp_imp,
                budget_expense_unit_upkeep=exp_upkeep,
                budget_expense_corruption=exp_corr,
                budget_expense_ratio_imf=ratio_imf,
                budget_expense_ratio_research=ratio_research,
                budget_expense_ratio_tourism=ratio_tourism,
                budget_expense_ratio_infra=ratio_infra,
                budget_expense_ratio_telecom=ratio_telecom,
                budget_expense_ratio_education=ratio_edu,
                budget_expense_ratio_environ=ratio_env,
                budget_expense_ratio_healthcare=ratio_hc,
                budget_expense_ratio_government=ratio_gov,
                budget_expense_ratio_propaganda=ratio_prop,
                birth_rate=birth,
                death_rate=death,
                pop_15_65_unemployed=unemp,
                pop_in_poverty=pop_pov,
                gvt_approval=gvt_appr,
                gvt_approval_expected=appr_exp,
                gvt_stability=gvt_stab,
                gvt_stability_expected=stab_exp,
                human_development=hdi,
                corruption_level=corr,
                corruption_level_expected=corr_exp,
                pop_political_ideology=pop_ideo,
                country_political_ideology=effective_c_pol_ideo,
                country_economic_model=c_econ_model,
                emigration_closed=emig_closed,
                immigration_closed=immig_closed,
                emigration_level=emig,
                immigration_level=immig,
                global_tax_mod=gtax_mod,
                ai_hierarchical_distance=ai_hier,
                ai_male_female=ai_mf,
                ai_individualism=ai_ind,
                economic_health=econ_health,
                freedom_of_speech=freedom_speech,
                freedom_of_demonstration=freedom_demo,
                child_labor=child_labor,
                next_election=next_elec,
                leader_party_id=leader_pid,
                party_count=pc,
                max_religion_pct=max_rel_pct,
                max_language_pct=max_lang_pct,
                politic_rank=pol_rank,
                economic_rank=econ_rank,
                military_rank=mil_rank,
                politic_strength=pol_str,
                economic_strength=econ_str,
                military_strength=mil_str,
                area_total=area_tot,
                gdp_value_base=gdp_base,
                telecom_level_expected=tel_exp,
                infrastructure_expected=infra_exp,
                last_iteration=last_iter,
                pop_15=p15,
                pop_15_65=p1565,
                pop_65=p65,
                gdp_value=gdp,
                gdp_growth=gdp_growth,
                economic_activity=economic_activity,
                demand_total=dem_total,
                budget_revenues=brevs,
                budget_expenses=bexps,
                population=pop,
                pop_political_control=pop_pol_ctrl,
                resource_production_total=prod_tot,
                resource_demand_total=dem_tot_r,
                demand_factor=demand_factor,
                production_factor=production_factor,
                resource_import_total=imp_tot,
                resource_export_total=exp_tot,
                desired_trade=tuple(desired),
                resource_flags=tuple(flags),
                resource_gdp=tuple(gdp_shares),
                research=research,
                resources=tuple(res_rows),
                parties=tuple(party_rows),
                internal_laws=internal_laws_tuple,
                political_pressure=political_pressure,
                climate_stid=climate_stid,
                amds_level=amds_level,
                area_water=area_water,
                area_land=area_land,
                arable_land=arable_land,
                forest_land=forest_land,
                parks_land=parks_land,
                unused_land=unused_land,
                telecom_level=telecom_level,
                infrastructure=infrastructure,
                language_populations=tuple(lang_pops),
                religion_populations=tuple(rel_pops),
                official_language_ids=status_sets[1],
                official_religion_ids=status_sets[3],
                religion_ids=tuple(rel_ids),
                language_ids=tuple(lang_ids),
                illegal_language_ids=illegal_langs,
                illegal_religion_ids=illegal_rels,
                covert_cells=tuple(covert_cells),
                missiles=missiles,
            )
        )

    return countries, r.pos


def missiles_to_polars(countries: list[SP2CountrySaveRecord]) -> pl.DataFrame:
    records = [m for country in countries for m in country.missiles]
    if len({m.missile_id for m in records}) != len(records):
        raise ValueError("Duplicate missile ID in country rosters")
    return pl.DataFrame(
        records,
        schema={
            "missile_id": pl.Int64,
            "design_id": pl.Int64,
            "country_id": pl.Int64,
            "quantity": pl.Int64,
            "from_sub": pl.Boolean,
            "sub_id": pl.Int64,
        },
    )


def countries_to_polars(countries: list[SP2CountrySaveRecord]) -> pl.DataFrame:
    """Convert decoded SP2CountrySaveRecord list into a canonical Polars DataFrame."""
    return pl.DataFrame(
        {
            "id": [c.country_id for c in countries],
            "activated": [c.activated for c in countries],
            "interest_level": [c.interest_level for c in countries],
            "personal_income_tax": [c.personal_income_tax for c in countries],
            "available_money": [c.monetary_supply_amount for c in countries],
            "accept_foreign_order": [c.accept_foreign_order for c in countries],
            "nuclear_ready": [c.nuclear_ready for c in countries],
            "martial_law": [c.martial_law for c in countries],
            "gvt_type": [c.gvt_type for c in countries],
            "inflation_level": [c.inflation_level for c in countries],
            "inflation_expected": pl.Series(
                [c.inflation_expected for c in countries], dtype=pl.Float64
            ),
            "budget_revenue_tax": [c.budget_revenue_tax for c in countries],
            "budget_revenue_exports": [c.budget_revenue_trade for c in countries],
            "budget_revenue_imf": [c.budget_revenue_imf for c in countries],
            "budget_revenue_tourism": [c.budget_revenue_tourism for c in countries],
            "budget_expense_security": [c.budget_expense_security for c in countries],
            "budget_expense_diplomacy": [c.budget_expense_diplomacy for c in countries],
            "budget_expense_imports": [c.budget_expense_imports for c in countries],
            "budget_expense_unit_upkeep": [
                c.budget_expense_unit_upkeep for c in countries
            ],
            "budget_expense_corruption": [
                c.budget_expense_corruption for c in countries
            ],
            "budget_expense_ratio_imf": [c.budget_expense_ratio_imf for c in countries],
            "budget_expense_ratio_research": [
                c.budget_expense_ratio_research for c in countries
            ],
            "budget_expense_ratio_tourism": [
                c.budget_expense_ratio_tourism for c in countries
            ],
            "budget_expense_ratio_infra": [
                c.budget_expense_ratio_infra for c in countries
            ],
            "budget_expense_ratio_telecom": [
                c.budget_expense_ratio_telecom for c in countries
            ],
            "budget_expense_ratio_education": [
                c.budget_expense_ratio_education for c in countries
            ],
            "budget_expense_ratio_environ": [
                c.budget_expense_ratio_environ for c in countries
            ],
            "budget_expense_ratio_healthcare": [
                c.budget_expense_ratio_healthcare for c in countries
            ],
            "budget_expense_ratio_government": [
                c.budget_expense_ratio_government for c in countries
            ],
            "budget_expense_ratio_propaganda": [
                c.budget_expense_ratio_propaganda for c in countries
            ],
            "birth_rate": [c.birth_rate for c in countries],
            "death_rate": [c.death_rate for c in countries],
            "pop_15_65_unemployed": [c.pop_15_65_unemployed for c in countries],
            "pop_in_poverty": [c.pop_in_poverty for c in countries],
            "gvt_approval": [c.gvt_approval for c in countries],
            "gvt_approval_expected": [c.gvt_approval_expected for c in countries],
            "gvt_stability": [c.gvt_stability for c in countries],
            "gvt_stability_expected": [c.gvt_stability_expected for c in countries],
            "human_development": [c.human_development for c in countries],
            "corruption_level": [c.corruption_level for c in countries],
            "corruption_level_expected": [
                c.corruption_level_expected for c in countries
            ],
            "pop_political_ideology": [c.pop_political_ideology for c in countries],
            "country_political_ideology": [
                c.country_political_ideology for c in countries
            ],
            "country_economic_model": [c.country_economic_model for c in countries],
            "emigration_closed": [c.emigration_closed for c in countries],
            "immigration_closed": [c.immigration_closed for c in countries],
            "emigration_level": [c.emigration_level for c in countries],
            "immigration_level": [c.immigration_level for c in countries],
            "global_tax_mod": [c.global_tax_mod for c in countries],
            "ai_hierarchical_distance": [c.ai_hierarchical_distance for c in countries],
            "ai_male_female": [c.ai_male_female for c in countries],
            "ai_individualism": [c.ai_individualism for c in countries],
            "economic_health": [c.economic_health for c in countries],
            "freedom_of_speech": [c.freedom_of_speech for c in countries],
            "freedom_of_demonstration": [c.freedom_of_demonstration for c in countries],
            "child_labor": [c.child_labor for c in countries],
            "next_election": [c.next_election for c in countries],
            "leader_party_id": [c.leader_party_id for c in countries],
            "party_count": [c.party_count for c in countries],
            "max_religion_pct": [c.max_religion_pct for c in countries],
            "max_language_pct": [c.max_language_pct for c in countries],
            "politic_rank": [c.politic_rank for c in countries],
            "economic_rank": [c.economic_rank for c in countries],
            "military_rank": [c.military_rank for c in countries],
            "politic_strength": [c.politic_strength for c in countries],
            "economic_strength": [c.economic_strength for c in countries],
            "military_strength": [c.military_strength for c in countries],
            "political_pressure": [c.political_pressure for c in countries],
            "climate_stid": [c.climate_stid for c in countries],
            "amds_level": [c.amds_level for c in countries],
            "area_water": [c.area_water for c in countries],
            "area_land": [c.area_land for c in countries],
            "arable_land": [c.arable_land for c in countries],
            "forest_land": [c.forest_land for c in countries],
            "parks_land": [c.parks_land for c in countries],
            "unused_land": [c.unused_land for c in countries],
            "telecom_level": [c.telecom_level for c in countries],
            "infrastructure": [c.infrastructure for c in countries],
            "area_total": [c.area_total for c in countries],
            "gdp_value_base": [c.gdp_value_base for c in countries],
            "telecom_level_expected": [c.telecom_level_expected for c in countries],
            "infrastructure_expected": [c.infrastructure_expected for c in countries],
            "last_iteration": [c.last_iteration for c in countries],
            "pop_15": [c.pop_15 for c in countries],
            "pop_15_65": [c.pop_15_65 for c in countries],
            "pop_65": [c.pop_65 for c in countries],
            "gdp_value": [c.gdp_value for c in countries],
            "gdp_growth": pl.Series([c.gdp_growth for c in countries], dtype=pl.Float64),
            "economic_activity": pl.Series(
                [c.economic_activity for c in countries], dtype=pl.Float64
            ),
            "budget_revenues": [c.budget_revenues for c in countries],
            "budget_expenses": [c.budget_expenses for c in countries],
            "population": [c.population for c in countries],
            "pop_political_control": [c.pop_political_control for c in countries],
            "resource_production_total": [
                c.resource_production_total for c in countries
            ],
            "demand_factor": [c.demand_factor for c in countries],
            "production_factor": pl.Series(
                [c.production_factor for c in countries], dtype=pl.Float64
            ),
            # The last synchronized demand can differ from the live resource
            # sum between country turns (sp2_country_data_holder.cpp:1908).
            "resource_demand_total": [c.demand_total for c in countries],
            "resource_import_total": [c.resource_import_total for c in countries],
            "resource_export_total": [c.resource_export_total for c in countries],
        }
    )


def country_resources_to_polars(countries: list[SP2CountrySaveRecord]) -> pl.DataFrame:
    """Export per-country, per-resource records (194 x 27 = 5,238 rows) to Polars."""
    cids: list[int] = []
    rids: list[int] = []
    prods: list[float] = []
    dems: list[float] = []
    imps: list[float] = []
    exps: list[float] = []
    shares: list[float] = []
    taxes: list[float] = []
    gvt_ctrls: list[bool] = []
    for c in countries:
        for res_idx, prod, dem, imp, exp, share, tax, gvt_ctrl in c.resources:
            cids.append(c.country_id)
            rids.append(res_idx)
            prods.append(prod)
            dems.append(dem)
            imps.append(imp)
            exps.append(exp)
            shares.append(share)
            taxes.append(tax)
            gvt_ctrls.append(gvt_ctrl)
    return pl.DataFrame(
        {
            "country_id": cids,
            "resource_id": rids,
            "production": prods,
            "demand": dems,
            "import": imps,
            "export": exps,
            "market_share": shares,
            "tax": taxes,
            "gvt_ctrl": gvt_ctrls,
        }
    )


def parties_to_polars(countries: list[SP2CountrySaveRecord]) -> pl.DataFrame:
    """Export all decoded GPoliticalParty records across all 194 countries into Polars."""
    pids: list[int] = []
    cids: list[int] = []
    nids: list[int] = []
    statuses: list[int] = []
    pcts: list[float] = []
    ideos: list[float] = []
    gvts: list[int] = []
    in_powers: list[bool] = []
    for c in countries:
        for p in c.parties:
            pids.append(p.party_id)
            cids.append(p.country_id)
            nids.append(p.name_id)
            statuses.append(p.status)
            pcts.append(p.percentage)
            ideos.append(p.political_ideology)
            gvts.append(p.gvt_type)
            in_powers.append(p.in_power)
    return pl.DataFrame(
        {
            "party_id": pids,
            "country_id": cids,
            "name_id": nids,
            "status": statuses,
            "percentage": pcts,
            "political_ideology": ideos,
            "gvt_type": gvts,
            "in_power": in_powers,
        }
    )


def market_resources_to_polars(
    countries: list[SP2CountrySaveRecord], prefixes: tuple[str, ...]
) -> pl.DataFrame:
    """Project save records into the engine's wide economic table.

    The existing economy stores gross production and demand in its desired
    columns. Preserve actual flows separately for inspection before clearing.
    """
    if len(prefixes) != 27 or len(set(prefixes)) != 27:
        raise ValueError(
            "Expected the 27 unique runtime resource prefixes in SDK order"
        )
    ids = [c.country_id for c in countries]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate country in resource snapshot")
    for country in countries:
        if country.activated and [r[0] for r in country.resources] != list(range(27)):
            raise ValueError(f"Invalid resource order for country {country.country_id}")
    columns: dict[str, pl.Series] = {"id": pl.Series(ids, dtype=pl.Int64)}
    for index, prefix in enumerate(prefixes):
        # Retain explicit public orders separately from gross output and consumption.
        columns[f"{prefix}_gdp"] = pl.Series(
            [c.resource_gdp[index] if c.resource_gdp else None for c in countries],
            dtype=pl.Float64,
        )
        columns[f"{prefix}_meet_consumption"] = pl.Series(
            [
                bool(c.resource_flags[index] & 4) if c.resource_flags else True
                for c in countries
            ],
            dtype=pl.Boolean,
        )
        for side, key in enumerate(("import", "export")):
            columns[f"{prefix}_{key}_order"] = pl.Series(
                [
                    c.desired_trade[index][side] if c.desired_trade else 0.0
                    for c in countries
                ],
                dtype=pl.Float64,
            )
        columns[f"{prefix}_legal"] = pl.Series(
            [
                bool(c.resource_flags[index] & 2) if c.resource_flags else c.activated
                for c in countries
            ],
            dtype=pl.Boolean,
        )
        for offset, suffix in enumerate(
            (
                "export_desired",
                "import_desired",
                "import",
                "export",
                "market_share",
                "taxes",
                "gvt_ctrl",
            ),
            start=1,
        ):
            flag = suffix == "gvt_ctrl"
            values = [
                c.resources[index][offset] if c.activated else (False if flag else 0.0)
                for c in countries
            ]
            columns[f"{prefix}_{suffix}"] = pl.Series(
                values, dtype=pl.Boolean if flag else pl.Float64
            )
    return pl.DataFrame(columns)

def scheduler_checkpoint(raw: bytes, countries: pl.DataFrame) -> dict[str, float | int]:
    """Identify the unique v7 WorldBehavior prefix by independent country clocks."""
    import struct

    ordered = countries.sort("id")
    stamps = ordered["last_iteration"]
    latest = stamps.max()
    ordinal = (stamps.arg_max() + 1) % ordered.height + 1
    # The SDK adds a single precision constant to a double timestamp.
    interval = struct.unpack("<f", struct.pack("<f", 0.0705))[0]
    deadline = latest + interval
    marker = struct.pack("<hd", ordinal, deadline)
    offset = raw.find(marker)
    if offset < 0 or raw.find(marker, offset + 1) >= 0 or offset + 34 > len(raw):
        raise ValueError("Missing or ambiguous scheduler checkpoint")
    previous = struct.unpack_from("<d", raw, offset + 26)[0]
    if previous != stamps[0] or not 0 <= previous <= latest:
        raise ValueError("Inconsistent budget clock")
    return {"internal_counter":ordinal,"next_iteration_days":deadline,
            "last_budget_iteration_days":previous,"iteration_step_days":interval}
