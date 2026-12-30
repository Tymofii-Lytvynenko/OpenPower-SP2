"""Contract tests use a tiny two-country world and the public UI frame."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.capital import CapitalAction, capital_choices, execute_capital
from sp2.country_labels import LAW_LABELS, active_parties
from sp2.domestic import DomesticAction, execute_domestic
from sp2.internal_laws import (
    GROUP_STATUSES,
    LAW_FIELDS,
    InternalLawsAction,
    execute_laws,
)
from sp2.politics_panels import election_date
from sp2.service_records import _feed, _notices
from test_politics_panels import _frame, _panel, _state


def world():
    state = _state()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("internal_laws", [[True] * 9, [False] * 9]),
        pl.Series("language_ids", [[4, 8], [4]]),
        pl.Series("language_populations", [[25, 75], [100]]),
        pl.Series("official_language_ids", [[4], [4]]),
        pl.Series("illegal_language_ids", [[8], []]),
        pl.Series("capital_id", [1, 2]),
        pl.lit(0.5).alias("gvt_approval"),
        pl.lit(0.8).alias("gvt_stability"),
        pl.lit(0.5).alias("country_political_ideology"),
        pl.lit(0.02).alias("birth_rate"),
        pl.lit(0.5).alias("ai_hierarchical_distance"),
        pl.lit(0.5).alias("ai_individualism"),
        pl.lit(0.5).alias("ai_male_female"),
    )
    state.tables["sp2_territories"] = pl.DataFrame(
        {
            "id": [1, 2, 3, 4],
            "country_id": [1, 2, 1, 1],
            "military_owner_id": [1, 2, 1, 2],
        }
    )
    state.tables["sp2_cities"] = pl.DataFrame(
        {"id": [1, 2, 3, 4], "region_id": [1, 2, 3, 4], "name": ["A", "B", "C", "D"]}
    )
    return state


def test_capital_ownership_and_stability():
    state = world()
    move = CapitalAction("p", 1, 3, True)
    assert capital_choices(state.tables, 1) == {1: "A", 3: "C"}
    for invalid in (
        replace(move, actor_country_id=2),
        replace(move, capital_id=4),
        replace(move, capital_id=True),
        replace(move, capital_id=2),
    ):
        assert not execute_capital(state, invalid).accepted
    assert execute_capital(state, move).accepted
    assert not execute_capital(state, move).accepted
    row = state.tables["sp2_countries"].row(0, named=True)
    assert row["capital_id"] == 3 and row["martial_law"]
    # sp2_politic_event_handler.cpp applies martial law before relocation.
    assert row["gvt_stability"] == pytest.approx((0.8 + 0.04) * 0.95)
    standalone = world()
    assert execute_capital(standalone, replace(move, martial_law=None)).accepted
    assert standalone.tables["sp2_countries"]["gvt_stability"][0] == pytest.approx(0.76)


@pytest.mark.parametrize("missing", ["gvt_type", "gvt_stability", "martial_law"])
def test_combined_relocation_requires_transition_data(missing):
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].drop(missing)
    before = dict(state.tables)
    revisions = dict(state._table_revisions)
    assert not execute_capital(state, CapitalAction("p", 1, 3, True)).accepted
    assert all(table.equals(state.tables[key]) for key, table in before.items())
    assert state._table_revisions == revisions


def test_martial_law_does_not_stack():
    state = world()
    action = DomesticAction("p", 1, "martial_law", True)
    for value, expected in ((True, 0.84), (True, 0.84), (False, 0.8)):
        assert execute_domestic(state, replace(action, value=value)).accepted
        assert state.tables["sp2_countries"]["gvt_stability"].to_list() == pytest.approx(
            [expected, 0.8]
        )


def test_hector_serialized_dates_and_martial_law():
    row = {"gvt_type": 9, "next_election": 643137408000}
    assert election_date(row, False) == "2001-01-01"
    assert election_date(row, True) == "-"
    assert election_date(dict(row, gvt_type=5), False) == "-"
    row["next_election"] = (2004 * 372 + 31 + 28) * 864000
    assert election_date(row, False) == "2004-02-29"
    row["next_election"] += 864000
    assert election_date(row, False) == "-"


def test_constitution_close_reject_retry_and_acknowledgement():
    state = world()
    panel = _panel("CONSTITUTIONAL_FORM")
    frame = _frame("constitutional_form.martial_law")
    frame.net_client.send_action.side_effect = ["first", "retry"]
    assert panel.render(state, frame)
    panel.request_close()
    frame.ui.confirm_close.return_value = True
    assert panel.render(state, frame)
    frame.ui.slots.return_value.button.side_effect = None
    frame.ui.slots.return_value.button.return_value = False
    assert panel.render(state, frame)
    frame.net_client.send_action.assert_called_once()
    state.journal.command_results.append({"command_id": "first", "status": "rejected"})
    assert panel.render(state, frame)
    assert panel.draft and not panel.closing
    panel.request_close()
    assert panel.render(state, frame)
    state.journal.command_results.append({"command_id": "retry", "status": "executed"})
    assert not panel.render(state, frame)
    assert panel.draft is None


def test_concurrent_law_edits_include_official_group_and_fertility():
    state = world()
    command = InternalLawsAction(
        "p",
        1,
        (
            ("language", 4, "illegal"),
            ("language", 8, "legal"),
            ("contraception", 0, False),
            ("women_suffrage", 0, False),
        ),
    )
    assert execute_laws(state, command).accepted
    row = state.tables["sp2_countries"].row(0, named=True)
    assert row["illegal_language_ids"] == [4] and not row["official_language_ids"]
    assert row["birth_rate"] == pytest.approx(0.04)
    assert row["country_political_ideology"] == pytest.approx(0.575)
    assert row["gvt_stability"] == pytest.approx(0.7)
    assert state.tables["sp2_relations"]["relation"][0] == pytest.approx(-65.5)
    committed = dict(state.tables)
    assert execute_laws(state, command).reason == "Unchanged"
    assert [e["field"] for e in state.globals["sp2_political_events"]] == [
        "language", "language", "women_suffrage", "contraception",
    ]
    assert all(frame.equals(state.tables[name]) for name, frame in committed.items())


@pytest.mark.parametrize("field", LAW_FIELDS)
@pytest.mark.parametrize("action", ["InternalLawsAction", "DomesticAction"])
def test_policy_reports_keep_receipts_private_and_publish_transitions_once(field, action):
    state = world()
    state.globals.update(sp2_player_id="p", sp2_pending_minutes=240)
    assert tuple(LAW_LABELS) == LAW_FIELDS
    for seq, enabled in enumerate((False, True), 1):
        order = InternalLawsAction("p", 1, ((field, 0, enabled),))
        result = execute_laws(state, order)
        assert result.accepted
        state.journal.append_command_result({
            "command_id": str(seq), "sequence": seq, "actor_id": "p", "message": result.reason,
            "status": "executed", "action_type": action,
        })
        assert execute_laws(state, order).reason == "Unchanged"
        event = state.globals["sp2_political_events"][-1]
        assert (event["sequence"], event["minute"], event["field"]) == (seq, 240, field)
        assert event["old"] is not enabled and event["new"] is enabled
        feed = _feed(state, _frame(), set())
        assert len(feed) == len(_notices(state, _frame())) == seq
        statuses = ("limited", "unlimited") if field == "number_of_children" else ("prohibited", "legalized")
        assert feed[0].subject == f"{LAW_LABELS[field]} {statuses[enabled]}"
        assert not _feed(state, _frame(), {"political"})
    state.journal.append_command_result({
        "command_id": "3", "sequence": 3, "actor_id": "p", "message": "Unchanged",
        "status": "executed", "action_type": action,
    })
    assert len(_feed(state, _frame(), set())) == 2
    assert len(_notices(state, _frame())) == 3


@pytest.mark.parametrize("reverse", [False, True])
def test_clamp_each_law_before_applying_the_next(reverse):
    state = world()
    pairs = state.tables["sp2_relations"].with_columns(pl.lit(99.0).alias("relation"))
    if reverse:
        pairs = pairs.with_columns(country_a="country_b", country_b="country_a")
    state.tables["sp2_relations"] = pairs
    # Legalizing group 8 reaches the ceiling before banning group 4 costs ten.
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("language_ids", [[4, 8], [4, 8]]),
        pl.Series("official_language_ids", [[4], [4, 8]]),
    )
    order = InternalLawsAction("p", 1, (("language", 8, "legal"), ("language", 4, "illegal")))
    assert execute_laws(state, order).accepted
    assert state.tables["sp2_relations"]["relation"].item() == 90
    assert pairs["relation"].item() == 99


@pytest.mark.parametrize("kind", ["language", "religion"])
@pytest.mark.parametrize("old", GROUP_STATUSES)
@pytest.mark.parametrize("new", GROUP_STATUSES)
def test_group_status_transitions(kind, old, new):
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series(f"{kind}_ids", [[4, 8], [4]]),
        pl.Series(f"{kind}_populations", [[25, 75], [100]]),
        pl.Series(f"official_{kind}_ids", [[4] if old == "official" else [], [4]]),
        pl.Series(f"illegal_{kind}_ids", [[4] if old == "illegal" else [], []], dtype=pl.List(pl.Int64)),
    )
    state.globals[f"sp2_{kind}_labels"] = {"4": "Group A"}
    order = InternalLawsAction("p", 1, ((kind, 4, new),))
    assert execute_laws(state, order).accepted
    assert execute_laws(state, order).reason == "Unchanged"
    if old == new:
        assert not state.globals.get("sp2_political_events")
        return
    report, = _feed(state, _frame(), set())
    assert report.subject == f"{kind.title()} / Group A"
    assert f"{old.title()} → {new.title()}" in report.message
    assert report.country == 1 and report.position is None


@pytest.mark.parametrize("failure", ["regime", "missing", "duplicate", "null", "nan"])
def test_late_failure_rolls_back_law_reports_and_all_effects(failure):
    state = world()
    pairs = state.tables["sp2_relations"]
    if failure == "regime":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(0.101).alias("gvt_stability"), pl.lit(0.09).alias("gvt_stability_expected"),
            pl.lit(True).alias("freedom_of_demonstration"),
        )
    elif failure == "missing":
        pairs = pairs.clear()
    elif failure == "duplicate":
        pairs = pl.concat([pairs, pairs])
    else:
        pairs = pairs.with_columns(pl.lit(None if failure == "null" else float("nan"), dtype=pl.Float64).alias("relation"))
    state.tables["sp2_relations"] = pairs
    before = dict(state.tables)
    order = InternalLawsAction("p", 1, (("language", 8, "legal"), ("language", 4, "illegal")))
    result = execute_laws(state, order)
    assert not result.accepted
    assert result.reason == ("Government transition unavailable" if failure == "regime" else "Incomplete policy relations")
    assert not state.globals.get("sp2_political_events")
    assert all(table.equals(state.tables[key]) for key, table in before.items())


@pytest.mark.parametrize(
    "bad",
    [
        ("language", 4, "illegal"),
        ("religion", 999, "legal"),
        ("language", True, "official"),
        ("women_suffrage", 0, 1),
        ("women_suffrage", 1, True),
        ("party_banned", 1, True),
        ("illegal_language_ids", 0, False),
        ("language", 4, "restricted"),
    ],
)
def test_invalid_and_last_legal_rejected_atomically(bad):
    state = world()
    before = dict(state.tables)
    order = InternalLawsAction("p", 1, (("contraception", 0, False), bad))
    assert not execute_laws(state, order).accepted
    assert all(frame.equals(state.tables[name]) for name, frame in before.items())


@pytest.mark.parametrize("field", LAW_FIELDS)
def test_law_status_can_be_reverted_before_apply(field):
    state = world()
    panel = _panel("INTERNAL_LAWS")
    widget = "laws.value." + field
    panel.render(state, _frame(widget))
    assert panel.drafts[field, None].value is False
    frame = _frame(widget, "laws.apply")
    panel.render(state, frame)
    assert not panel.drafts
    frame.net_client.send_action.assert_not_called()


def test_group_choices_stay_on_their_tab_and_country_until_apply():
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("religion_ids", [[4], [4]]), pl.Series("religion_populations", [[100], [100]]),
        pl.Series("official_religion_ids", [[], [4]]), pl.Series("illegal_religion_ids", [[], []]),
    )
    panel = _panel("INTERNAL_LAWS")
    panel.render(state, _frame("identity.1.language.4.status.legal"))
    page = _frame("identity.1.religion.4.status.official")
    page.ui.slots.return_value.button_at.side_effect = (
        lambda slot, title, key, **kwargs: key == "identity.tab.religion"
    )
    panel.render(state, page)
    assert panel.groups.drafts == {("language", 4): "legal", ("religion", 4): "official"}
    page.net_client.send_action.assert_not_called()
    panel.render(state, _frame("identity.1.religion.4.status.legal"))
    assert panel.groups.drafts == {("language", 4): "legal"}
    foreign = replace(
        _frame("identity.2.religion.4.status.legal", "laws.apply"), target_tag="2", is_own_country=False
    )
    panel.render(state, foreign)
    assert not panel.groups.drafts
    assert not foreign.ui.slots.return_value.combo_at.call_args_list[0].kwargs["enabled"]
    foreign.net_client.send_action.assert_not_called()


def test_ui_sends_one_principal_bound_batch():
    state = world()
    pane = _panel("INTERNAL_LAWS")
    frame = _frame("laws.value.women_suffrage")
    pane.render(state, frame)
    frame = _frame("laws.value.number_of_children", "laws.apply")
    pane.render(state, frame)
    command = InternalLawsAction(
        "p", 1, (("women_suffrage", 0, False), ("number_of_children", 0, False))
    )
    frame.net_client.send_action.assert_called_once_with(command)
    assert not execute_laws(state, replace(command, actor_country_id=2)).accepted
    assert not execute_laws(
        state, replace(command, changes=command.changes * 2)
    ).accepted
    assert execute_laws(state, command).accepted
    assert state.tables["sp2_countries"]["internal_laws"][0].to_list()[2:4] == [
        False,
        False,
    ]


@pytest.mark.parametrize(
    ("name", "edit", "apply"),
    [
        ("CONSTITUTIONAL_FORM", "constitutional_form.martial_law", "constitutional_form.apply"),
        ("INTERNAL_LAWS", "laws.value.women_suffrage", "laws.apply"),
    ],
)
def test_close_confirmation_keeps_the_draft_visible_and_frozen(name, edit, apply):
    state = world()
    panel = _panel(name)
    panel.render(state, _frame(edit))
    panel.request_close()
    frame = _frame(edit, apply)
    frame.ui.confirm_close.return_value = None
    assert panel.render(state, frame)
    frame.ui.confirm_close.assert_called_once()
    frame.ui.slots.return_value.frame.assert_called()
    frame.net_client.send_action.assert_not_called()
    assert panel.draft if name == "CONSTITUTIONAL_FORM" else panel.drafts


def test_laws_dirty_close_reject_retry_and_acknowledgement():
    state = world()
    panel = _panel("INTERNAL_LAWS")
    panel.render(state, _frame("laws.value.women_suffrage"))
    panel.render(state, _frame("identity.1.language.8.status.legal"))
    frame = _frame()
    frame.net_client.send_action.side_effect = ["first", "retry"]
    panel.request_close()
    frame.ui.confirm_close.return_value = True
    assert panel.render(state, frame)
    assert panel.pending == "first" and panel.drafts and panel.groups.drafts
    expected = InternalLawsAction(
        "p", 1, (("women_suffrage", 0, False), ("language", 8, "legal"))
    )
    frame.net_client.send_action.assert_called_once_with(expected)
    # A pending receipt freezes edits and keeps the close request waiting.
    assert panel.render(state, _frame("laws.value.contraception"))
    state.journal.command_results.append(
        {"command_id": "first", "status": "rejected", "message": "rejected"}
    )
    assert panel.render(state, frame)
    assert panel.pending is None and panel.drafts and panel.groups.drafts
    assert not panel.closing
    panel.request_close()
    assert panel.render(state, frame)
    assert panel.pending == "retry"
    assert frame.net_client.send_action.call_count == 2
    frame.net_client.send_action.assert_called_with(expected)
    state.journal.command_results.append({"command_id": "retry", "status": "executed"})
    assert not panel.render(state, frame)
    assert not panel.drafts and not panel.groups.drafts


def test_laws_dirty_close_discard_and_owner_data_loss_clear_drafts():
    state = world()
    panel = _panel("INTERNAL_LAWS")
    panel.drafts[("women_suffrage", None)] = DomesticAction("p", 1, "women_suffrage", False)
    panel.groups.drafts[("language", 8)] = "legal"
    frame = _frame()
    panel.request_close()
    frame.ui.confirm_close.return_value = False
    assert not panel.render(state, frame)
    assert not panel.drafts and not panel.groups.drafts

    panel.drafts[("women_suffrage", None)] = DomesticAction("p", 1, "women_suffrage", False)
    foreign = replace(_frame(), target_tag="2")
    panel.request_close()
    assert not panel.render(state, foreign)
    assert not panel.drafts and not panel.groups.drafts

    panel.drafts[("women_suffrage", None)] = DomesticAction("p", 1, "women_suffrage", False)
    missing = replace(_frame(), target_tag="3")
    panel.render(state, missing)
    assert not panel.drafts and not panel.groups.drafts


def test_laws_draft_cannot_fall_back_to_standalone_on_data_loss():
    state = world()
    panel = _panel("INTERNAL_LAWS")
    panel.render(state, _frame("laws.value.freedom_of_speech"))
    assert panel.drafts
    state.tables["sp2_countries"] = state.tables["sp2_countries"].drop("gvt_approval")
    frame = _frame("laws.apply")
    panel.render(state, frame)
    assert not panel.drafts
    frame.net_client.send_action.assert_not_called()


def test_laws_partial_older_save_requires_single_receipted_action():
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(None).alias("gvt_approval")
    )
    panel = _panel("INTERNAL_LAWS")
    panel.drafts[("women_suffrage", None)] = DomesticAction("p", 1, "women_suffrage", False)
    panel.drafts[("freedom_of_speech", None)] = DomesticAction("p", 1, "freedom_of_speech", False)
    frame = _frame("laws.apply")
    panel.render(state, frame)
    frame.net_client.send_action.assert_not_called()
    assert len(panel.drafts) == 2

    panel.drafts.pop(("women_suffrage", None))
    frame.net_client.send_action.return_value = "single"
    panel.render(state, frame)
    frame.net_client.send_action.assert_called_once_with(
        DomesticAction("p", 1, "freedom_of_speech", False)
    )
    assert panel.pending == "single"

def test_overview_reports_saved_election_and_current_regime_without_making_up_history():
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(643137408000).alias("next_election"),
        pl.lit(0.19).alias("political_pressure"),
    )
    state.tables["sp2_parties"] = pl.DataFrame({
        "party_id": [1, 2], "country_id": [1, 1], "gvt_type": [9, 6],
        "name_id": [7, 8], "in_power": [True, True],
    })
    state.globals["sp2_party_labels"] = {"7": "Alpha", "8": "Beta"}
    frame = _frame("political_overview.laws")
    assert _panel("POLITICAL_OVERVIEW").render(state, frame)
    frame.ui.text_wrapped.assert_any_call("Ruling authority: Alpha")
    frame.ui.text_wrapped.assert_any_call("Capital: A")
    frame.ui.text.assert_any_call("Next election: 2001-01-01")
    frame.ui.text.assert_any_call("Number of children - Unlimited")
    frame.ui.text.assert_any_call("Same-sex marriage - Allowed")
    assert frame.ui.meter.call_args.args[:2] == ("Political pressure: 19.0%", 19)
    assert frame.ui.table.call_args.args[1:] == (
        ("Share", "In power", "Party"), (("-", "Yes", "Alpha"),)
    )
    frame.open_panel.assert_called_once_with("INTERNAL_LAWS")
    frame.net_client.send_action.assert_not_called()


def test_long_party_name_keeps_fixed_status_slot_and_preserves_row_identity():
    frame = _frame()
    name = "Long localized political organization " * 3
    party = {"party_id": 42, "label": name, "status": 1}
    _panel("INTERNAL_LAWS")._party_table(frame, {}, False, [party])
    assert frame.ui.row_list.call_args.args[1:3] == ("lstInternalLawsGroups", ("laws.party.42.status",))
    slots = frame.ui.slots.return_value
    slots.text.assert_any_call("lblName", name, tooltip=name)
    slots.text.assert_any_call("lblPerc", "--", right=True)
    slots.combo_at.assert_called_once_with(
        "cboStatus", "##status", 0, ("Legal", "Illegal"), "laws.party.42.status", enabled=False,
    )


def test_single_party_law_list_uses_only_the_democratic_incumbent():
    state = world()
    row = {"id": 1, "gvt_type": 8, "leader_party_id": 12}
    state.tables["sp2_parties"] = pl.DataFrame({
        "country_id": [1, 1, 1, 2],
        "party_id": [11, 12, 13, 14],
        "gvt_type": [8, 9, 9, 9],
        "in_power": [True, True, False, True],
        "status": [1, 1, 1, 1],
        "percentage": [1.0, 0.751, 0.249, 1.0],
    })
    parties = active_parties(state, row, internal_laws=True)
    assert [p["party_id"] for p in parties] == [12]
    assert [p["party_id"] for p in active_parties(state, row)] == [11]
    frame = _frame()
    panel = _panel("INTERNAL_LAWS")
    panel._party_table(frame, row, True, parties)
    slots = frame.ui.slots.return_value
    slots.text_at.assert_any_call("cboStatus", "In power", offset=(3, 2))
    slots.text.assert_any_call("lblPerc", "75.1%", right=True)
    slots.combo_at.assert_not_called()
    assert not panel.drafts
    frame.net_client.send_action.assert_not_called()
    state.tables["sp2_parties"] = state.tables["sp2_parties"].drop("in_power")
    assert not active_parties(state, row, internal_laws=True)


def test_migration_pending_rejection_retry_and_target_change():
    state = world()
    panel = _panel("MIGRATION")
    frame = _frame("laws.apply")
    assert panel.render(state, _frame("migration.immigration"))
    frame.net_client.send_action.side_effect = ["first", "retry"]
    assert panel.render(state, frame)
    assert panel.render(state, frame)
    frame.net_client.send_action.assert_called_once()
    state.journal.command_results.append({"command_id": "first", "status": "rejected"})
    assert panel.render(state, _frame())
    assert panel.notice == "rejected"
    assert panel.render(state, frame)
    assert panel.pending == "retry"
    assert panel.render(state, replace(frame, target_tag="2", is_own_country=False))
    assert not panel.pending and not panel.notice
    assert frame.net_client.send_action.call_count == 2


def test_missing_border_flag_cannot_be_inferred_or_overwritten():
    state = world()
    countries = state.tables["sp2_countries"].with_columns(
        pl.Series("immigration_closed", [None, False])
    )
    state.tables["sp2_countries"] = countries
    frame = _frame("migration.immigration", "laws.apply")
    assert _panel("MIGRATION").render(state, frame)
    frame.net_client.send_action.assert_not_called()
    assert not execute_domestic(state, DomesticAction("p", 1, "immigration_closed", False)).accepted
    assert countries.equals(state.tables["sp2_countries"])


def test_migration_and_law_share_one_authorized_transaction():
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("emigration_closed", [False, True]),
        pl.Series("immigration_level", [0.05, 0.07]),
    )
    panel = _panel("INTERNAL_LAWS")
    edit = _frame("migration.immigration", "migration.emigration", "laws.value.women_suffrage")
    assert panel.render(state, edit)
    edit.net_client.send_action.assert_not_called()
    assert edit.ui.window.call_args.kwargs["layout_template"] == "Internal_Laws"
    send = _frame("laws.apply")
    assert panel.render(state, send)
    action = send.net_client.send_action.call_args.args[0]
    assert isinstance(action, InternalLawsAction)
    assert set(action.changes) == {
        ("emigration_closed", 0, True),
        ("immigration_closed", 0, False),
        ("women_suffrage", 0, False),
    }
    before = dict(state.tables)
    for invalid in (
        replace(action, player_id="ai"),
        replace(action, changes=(("immigration_closed", 3, False),)),
        replace(action, changes=(("emigration_closed", 0, 1),)),
    ):
        assert not execute_laws(state, invalid).accepted
    state.tables["sp2_countries"] = before["sp2_countries"].drop("immigration_closed")
    missing = dict(state.tables)
    assert not execute_laws(state, action).accepted
    assert all(table.equals(state.tables[k]) for k, table in missing.items())
    state.tables["sp2_countries"] = before["sp2_countries"]
    assert execute_laws(state, action).accepted
    countries = state.tables["sp2_countries"]
    assert countries.row(0, named=True)["internal_laws"][2] is False
    assert countries.select("emigration_closed", "immigration_closed", "immigration_level").row(0) == (True, False, 0.05)
    assert countries.tail(1).equals(before["sp2_countries"].tail(1))
