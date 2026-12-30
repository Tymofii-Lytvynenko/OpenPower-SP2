import polars as pl
import pytest
from sp2.controllers import Controller, register_controller
from sp2.scripts import Intent, receipts, run_script
from sp2.systems.sp2_covert import SP2CovertAction, execute_covert_action
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from test_controller_host import engine, resume, scenario


def test_scripted_tick(tmp_path):
    state = scenario()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(False).alias("freedom_of_speech"),
        pl.lit(0.1).alias("budget_expense_ratio_healthcare"),
    )
    state.tables["sp2_country_resources"] = state.tables[
        "sp2_country_resources"
    ].with_columns(pl.lit(0.1).alias("meat_taxes"))
    scripts = [
        ("fiscal", "personal_income_tax", {"value": 0.25}),
        ("fiscal", "budget_expense_ratio_healthcare", {"value": 0.2}),
        ("resources", "meat_taxes", {"value": 0.3}),
        ("laws", "freedom_of_speech", {"value": True}),
        ("research", "start_amds", {}),
        ("treaties", "create_treaty", {}),
        ("treaties", "join_treaty", {"treaty_id": 999}),
    ]
    state.globals["sp2_controller_countries"] = {str(i): 1 for i in range(len(scripts))}

    def score(obj, view):
        assert view["sp2_countries"]["id"].to_list() == [1]
        view["sp2_countries"][0, "id"] = 99
        return 1.0

    def choose(score, options):
        return options[0] if score else None

    for i, (objective, operation, params) in enumerate(scripts):
        register_controller(state, Controller(str(i), 1, objective, 60))
        run_script(
            state,
            str(i),
            score,
            choose,
            lambda obj, view, op=operation, args=params: [Intent(op, args)],
        )
    assert state.tables["sp2_countries"]["id"].to_list() == [1, 2]
    runtime, state = resume(engine(), state, tmp_path)
    assert runtime.step(state, [], 1.0).success
    for i in range(len(scripts)):
        (result,) = receipts(state, str(i))
        assert result["accepted"] == (i != 6), result
    assert runtime.step(state, [], 1.0).success
    assert all(not receipts(state, str(i)) for i in range(len(scripts)))


@pytest.mark.parametrize("case", ["charge", "war"])
def test_failure_after_first_write(monkeypatch, case):
    state = scenario()
    before = state.create_checkpoint()
    write = state.update_table

    def fault(*args, **kwargs):
        write(*args, **kwargs)
        raise RuntimeError("injected write failure")

    monkeypatch.setattr(state, "update_table", fault)
    with pytest.raises(RuntimeError, match="injected"):
        if case == "charge":
            execute_covert_action(state, SP2CovertAction("player", "create_cell", 1))
        else:
            execute_military_action(
                state,
                SP2MilitaryAction("player", "declare_war", 1, target_country_id=2),
            )
    assert state.tables.keys() == before.tables.keys()
    assert all(state.tables[k].equals(v) for k, v in before.tables.items())
    assert state.create_checkpoint().table_revisions == before.table_revisions
    assert state.globals == before.globals


def test_pending_cannot_borrow_another_grant():
    from sp2.controllers import advance_controllers, queue_command
    from sp2.domestic import DomesticAction

    state = scenario()
    state.globals["sp2_controller_countries"] = {"a": 1, "b": 2}
    register_controller(state, Controller("a", 1, "fiscal", 60))
    queue_command(state, DomesticAction("a", 1, "personal_income_tax", 0.5))
    state.globals["sp2_controllers"]["a"]["pending"][0].update(
        player_id="b", actor_country_id=2
    )
    with pytest.raises(PermissionError):
        advance_controllers(state)
    assert not state.current_actions


def test_ehe_scalar_boundary(tmp_path):
    from sp2_importer.parsers import parse_ehe_defaults

    xml = tmp_path / "ehe_entities.xml"
    xml.write_text(
        "<EHE_ENTITIES><DEFAULT_SETTINGS><INERTIA>0.25</INERTIA><EXPERIENCE_LIST/></DEFAULT_SETTINGS></EHE_ENTITIES>"
    )
    assert parse_ehe_defaults(xml) == {"inertia": 0.25}


def test_conflicting_scripts_use_stable_order():
    from sp2.controllers import queue_command
    from sp2.domestic import DomesticAction

    state = scenario()
    state.globals["sp2_controller_countries"] = {"z": 1, "a": 1}
    for name, rate in (("z", 0.35), ("a", 0.15)):
        register_controller(state, Controller(name, 1, "fiscal", 60))
        queue_command(state, DomesticAction(name, 1, "personal_income_tax", rate))
    assert engine().step(state, [], 1.0).success
    assert state.tables["sp2_countries"]["personal_income_tax"][0] == 0.35
    assert [r["player_id"] for r in state.globals["sp2_domestic_action_results"]] == [
        "a",
        "z",
    ]
