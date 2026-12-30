"""Contract checks for the synthetic Free Play control audit."""

from free_play_command_audit import REVIEW
from free_play_control_audit import audit


def test_audit_covers_registered_panels_and_hud_in_both_contexts():
    report = audit()
    panels = set(report["registered_panels"])
    assert len(panels) == 36
    for context in report["contexts"].values():
        surfaces = context["surfaces"]
        assert panels | {"__hud__", "__context__"} <= surfaces.keys()
        assert not context["broken_panel_links"]
        assert set(context["summary"]["outside_navigation_graph"]) <= panels
        for surface in surfaces.values():
            for _, control, action, operation in surface["actions"]:
                key = action if operation is None else f"{action}.{operation}"
                assert REVIEW[key][0] == "ui", (control, key)
        assert all(
            not surface["state_mutated_on_render"] for surface in surfaces.values()
        )
        for surface in surfaces.values():
            enabled = {
                (c["test_id"], c["kind"]) for c in surface["controls"] if c["enabled"]
            }
            assert all(
                (c["test_id"], c["kind"]) in enabled
                for c in surface["no_observed_effect"]
            )
