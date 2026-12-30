"""Snapshot bindings for the original inspector and country information views."""

from collections.abc import Mapping
from dataclasses import fields, is_dataclass

import polars as pl
from sp2.country_labels import country_label
from sp2.map_navigation import map_point
from sp2.pillars import country_row, target_id
from sp2.map_text import tr
from src.shared.ui_sdk import Frame, PanelContribution, Snapshot


class RegionInspector:
    @staticmethod
    def owner_at(state: Snapshot, region: int) -> int | None:
        territories = state.tables.get("sp2_territories")
        if territories is None or not {"id", "country_id"}.issubset(territories.columns):
            return None
        rows = territories.filter(pl.col("id") == region)
        if rows.height != 1:
            return None
        return RegionInspector._country_id(state, rows["country_id"].item())

    @staticmethod
    def _country_id(state: Snapshot, value: object) -> int | None:
        countries = state.tables.get("sp2_countries")
        if (
            type(value) is not int or value <= 0 or countries is None
            or "id" not in countries or not countries.schema["id"].is_integer()
        ):
            return None
        return value if countries["id"].eq(value).sum() == 1 else None

    def render(self, state: Snapshot, frame: Frame) -> bool:
        ui = frame.ui
        with ui.window(
            tr(frame, "INSPECTOR"), x=400, y=200, w=300, h=400, test_id="inspector.panel"
        ) as opened:
            if not opened:
                return False
            rid = frame.selected_region_id
            table = state.tables.get("sp2_territories")
            if not rid or table is None or "id" not in table:
                ui.text_disabled(tr(frame, "Select a region..."))
                return True
            found = table.filter(pl.col("id") == rid)
            if found.height != 1:
                ui.text_disabled(tr(frame, "Region unavailable"))
                return True
            row = found.row(0, named=True)
            region = state.globals.get("sp2_region_labels", {}).get(str(rid))
            ui.header(f"{region} #{rid}" if region else f"{tr(frame, 'Region')} #{rid}")
            owner = self._country_id(state, row.get("country_id"))
            military = self._country_id(state, row.get("military_owner_id"))
            original = self._country_id(state, row.get("original_owner_id"))
            ui.text(f"{tr(frame, 'Political owner')}  {country_label(state, owner) if owner else '--'}")
            ui.text(f"{tr(frame, 'Military control')}  {country_label(state, military) if military else '--'}")
            if owner is not None and military is not None and owner != military:
                ui.text(tr(frame, "Political and military control differ"))
            ui.text(f"{tr(frame, 'Original owner')}  {country_label(state, original) if original else '--'}")
            ui.separator()
            for key in (
                "infrastructure",
                "telecom_level",
                "continent_id",
                "geo_group_id",
            ):
                if row.get(key) is not None:
                    ui.text(f"{tr(frame, key.replace('_', ' ').title())}  {row[key]:g}")
            point = map_point(state, region=rid)
            if ui.button(
                tr(frame, "Center Camera"), test_id="inspector.focus", enabled=point is not None
            ) and point is not None:
                frame.focus_point(*point)
            if ui.button(tr(frame, "Country information"), test_id="inspector.owner", enabled=owner is not None) and owner is not None:
                frame.select_target(str(owner), owner == state.globals.get("sp2_player_country_id"))
                frame.open_panel("COUNTRY_MORE_INFO")
            return True


class CountryInformation:
    def render(self, state: Snapshot, frame: Frame) -> bool:
        country = target_id(state, frame)
        label = country_label(state, country)
        with frame.ui.window(
            label.upper() + "###COUNTRY_MORE_INFO",
            x=max(0, int((frame.ui.viewport_width() - 519) / 2)),
            y=60,
            w=519,
            h=431,
            test_id="country_more_info.panel",
            layout_template="Country_Information_Window",
        ) as opened:
            if not opened:
                return False
            row = country_row(state, frame)
            if not row:
                frame.ui.text_disabled("Country unavailable")
                return True
            ui = frame.ui.slots("Country_Information_Window/frmInner")
            self._population(ui, row)
            ui.text("frmHumanDevelopment/lblTitle", "HUMAN DEVELOPMENT")
            ui.text("frmHumanDevelopment/lblInfrastructure", "Infrastructure")
            ui.text("frmHumanDevelopment/lblTelecommunication", "Telecommunication")
            for field, slot in (
                ("infrastructure", "Infrastructure"),
                ("telecom_level", "Telecom"),
            ):
                # The SDK reports country aggregates, not an unweighted region mean.
                value = row.get(field)
                ui.text(
                    "frmHumanDevelopment/txt" + slot,
                    "--" if value is None else f"{value:.1%}",
                    test_id="country.info." + field + ".value",
                )
            self._geography(ui, row, state.globals.get("sp2_climate_labels", {}))
            countries = state.tables["sp2_countries"]
            if "activated" in countries.columns:
                countries = countries.filter(pl.col("activated"))
            mean = (
                countries["human_development"].mean()
                if "human_development" in countries.columns
                else None
            )
            for key, title, hdi, color in (
                ("Country", label, row.get("human_development"), (0.3, 0.95, 0.6, 1)),
                ("World", "World", mean, (1, 0.78, 0.25, 1)),
            ):
                prefix = "frmHumanDevelopment/frmInner/"
                ui.text(
                    prefix + "lbl" + key,
                    title + (": --" if hdi is None else f": {hdi:.1%}"),
                    test_id="country.info.hdi." + key.lower(),
                )
                if hdi is not None:
                    ui.meter(prefix + "pic" + key, hdi, color)
            table = state.tables.get("sp2_territories")
            ids = (
                ()
                if table is None or not {"id", "country_id"} <= set(table.columns)
                else tuple(table.filter(pl.col("country_id") == country)["id"])
            )
            frame.ui.region_preview(
                "Country_Information_Window/frmInner/frmLand/frmMap/frmMap",
                ids,
                test_id="country.info.region_map",
            )
        return True

    @staticmethod
    def _geography(ui, row, climates):
        ui.text("frmTerrain/lblTitle", "TERRAIN")
        for field in ("land", "water", "total"):
            slot = field.title() + "Area"
            area = row.get("area_" + field)
            ui.text("frmTerrain/lbl" + slot, field.title() + " area (km²)")
            ui.text(
                "frmTerrain/txt" + slot,
                "--" if area is None else f"{area:,.0f}",
                test_id=f"country.info.{field}_area.value",
            )
        for slot, title, field in (
            ("ArableLand", "Arable land", "arable_land"),
            ("Forests", "Forests", "forest_land"),
            ("NationalParks", "Protected areas", "parks_land"),
            ("Unusable", "Other land", "unused_land"),
        ):
            share = row.get(field)
            ui.text(
                "frmLand/lbl" + slot,
                title,
                test_id="country.info.land_cover.label.txt" + slot,
            )
            if share is not None:
                ui.meter("frmLand/frm" + slot, share, (0.29, 0.52, 0.73, 1))
            ui.text(
                "frmLand/txt" + slot,
                "--" if share is None else f"{share:.1%}",
                test_id="country.info.land_cover.txt" + slot,
            )
        climate = climates.get(str(row.get("climate_stid")), "").strip()
        ui.text("frmClimate/lblTitle", "CLIMATE")
        ui.text(
            "frmClimate/frmInner/lblClimate",
            climate or "Unavailable",
            tooltip=climate or None,
            test_id="country.info.climate.value",
        )

    @staticmethod
    def _population(ui, row):
        ui.text("frmPopulation/lblTitle", "POPULATION")
        total = row.get("population")
        for slot, label, field in (
            ("15", "Under 15", "pop_15"),
            ("1565", "15 to 65", "pop_15_65"),
            ("65", "Over 65", "pop_65"),
            ("Total", "Total", "population"),
        ):
            value = row.get(field)
            ui.text("frmPopulation/lbl" + slot, label)
            ui.text(
                "frmPopulation/txt" + slot,
                "--" if value is None else f"{value:,.0f}",
                test_id="country.info.population." + slot.lower(),
            )
            ui.text(
                "frmPopulation/txt" + slot + "Ratio",
                "--" if value is None or not total else f"{value / total:.1%}",
            )
        for slot, title, field in (
            ("BirthRate", "Birth rate", "birth_rate"),
            ("DeathRate", "Death rate", "death_rate"),
        ):
            ui.text("frmPopulation/lbl" + slot, title)
            rate = row.get(field)
            ui.text(
                "frmPopulation/txt" + slot,
                "--" if rate is None else f"{rate:.1%}",
                test_id="country.info.population." + field,
            )


class DataInspector:
    def __init__(self):
        self.selected = ""
        self.page = 0
        self.order = ""
        self.query = ""
        self.descending = False
        self._source = None
        self._signature = None
        self._rows = ()

    def render(self, state: Snapshot, frame: Frame) -> bool:
        ui = frame.ui
        with ui.window(
            "DATA INSPECTOR",
            x=140,
            y=50,
            w=min(1000, int(ui.viewport_width() - 150)),
            h=min(700, int(ui.viewport_height() - 60)),
            test_id="data_inspector.panel",
        ) as opened:
            if not opened:
                self._source = None
                self._rows = ()
                return False
            values = {"[Obj] Time": state.time}
            values.update(
                {"[Table] " + key: table for key, table in state.tables.items()}
            )
            values.update(
                {"[Global] " + key: value for key, value in state.globals.items()}
            )
            choices = tuple(sorted(values))
            initial = choices.index(self.selected) if self.selected in choices else 0
            _, index = ui.combo(
                "Target", initial, choices, test_id="data_inspector.target"
            )
            if self.selected != choices[index]:
                self.selected = choices[index]
                self.page = 0
                self.order = ""
                self.query = ""
                self.descending = False
                self._source = None
                self._rows = ()
            value = values[self.selected]
            if isinstance(value, pl.DataFrame):
                self._dataframe(ui, value)
            elif isinstance(value, Mapping):
                ui.table(
                    "inspector.mapping",
                    ("Key", "Value"),
                    tuple((str(k), str(v)) for k, v in value.items()),
                )
            elif value is state.time:
                ui.table(
                    "inspector.time", ("Field", "Value"),
                    tuple((key, str(getattr(value, key))) for key in
                          ("total_minutes", "is_paused", "speed_level")),
                )
            elif is_dataclass(value) and not isinstance(value, type):
                ui.table(
                    "inspector.object", ("Field", "Value"),
                    tuple((field.name, str(getattr(value, field.name))) for field in fields(value)),
                )
            else:
                ui.text_wrapped(str(value))
            return True

    def _dataframe(self, ui, table):
        columns = tuple(table.columns)
        if not columns:
            ui.text_disabled("Empty table")
            return
        _, self.query = ui.input_text("Search", self.query, test_id="data_inspector.search")
        order = ("", *(key for key in columns if not table.schema[key].is_nested()))
        _, index = ui.combo(
            "Sort",
            order.index(self.order) if self.order in order else 0,
            order,
            test_id="data_inspector.sort",
        )
        self.order = order[index]
        if self.order:
            self.descending = bool(ui.choice(
                "data_inspector.direction", ("Ascending", "Descending"), int(self.descending)
            ))
        # ImGui tables allow at most 64 columns. Some resource ledgers have over 300.
        pages = tuple(
            f"Columns {i + 1}-{min(i + 20, len(columns))}"
            for i in range(0, len(columns), 20)
        )
        self.page = ui.choice(
            "data_inspector.columns", pages, min(self.page, len(pages) - 1)
        )
        headers = columns[self.page * 20 : (self.page + 1) * 20]
        signature = self.query.strip().casefold(), self.order, self.descending, self.page
        # Snapshot tables are replaced on revision. Reuse only the visible
        # page between frames of the same immutable table.
        if self._source is not table or self._signature != signature:
            self._rows = self._display_rows(table, headers, signature[0])
            self._source, self._signature = table, signature
        ui.text(f"{len(self._rows)} of {table.height} rows, {len(columns)} columns")
        ui.table(
            "inspector.data",
            headers,
            self._rows,
            height=ui.viewport_height() - 290,
        )

    def _display_rows(self, table, headers, query):
        if query:
            # Include nested policy vectors and columns outside the visible page.
            table = table.filter(pl.Series([
                any(query in str(value).casefold() for value in row if value is not None)
                for row in table.iter_rows()
            ], dtype=pl.Boolean))
        if self.order:
            table = table.sort(self.order, descending=self.descending, nulls_last=True, maintain_order=True)
        return tuple(tuple(map(str, row)) for row in table.select(headers).iter_rows())


def panels():
    return tuple(
        PanelContribution(key, factory, title, "tools", show_in_toggle_bar=False)
        for key, factory, title in (
            ("INSPECTOR", RegionInspector, "Inspector"),
            ("COUNTRY_MORE_INFO", CountryInformation, "Country More Info"),
            ("DATA_INSPECTOR", DataInspector, "Data Inspector"),
        )
    )
