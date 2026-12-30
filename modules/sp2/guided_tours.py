"""SP2 adaptation of OpenPower tutorial_guide_content, gated by live panels."""

from src.shared.ui_sdk import TutorialStep

GUIDES = {
    "interface": (
        "INTERFACE TUTORIAL",
        (
            TutorialStep(
                "Explore the globe",
                "Right-drag to rotate the globe. Use the wheel to zoom or hold Alt and draw a box with the left button. Left-click a region to select it.",
                arrow_target="world.viewport",
            ),
            TutorialStep(
                "Read the map",
                "Right-click a territory and open the inspector to see its owner and military control.",
                arrow_target="world.viewport",
            ),
            TutorialStep(
                "Select a country",
                "Choose a country in the main bar. Foreign targets are for inspection. Your command authority does not change.",
                arrow_target="hud.country",
            ),
            TutorialStep(
                "Open a domain panel",
                "The buttons at the lower left open Politics, Military, Economy, and Demographics. Each domain keeps its own tools and details.",
                arrow_target="hud.panel.pol",
            ),
            TutorialStep(
                "Use the main bar",
                "Use the bottom main bar to open Relations and inspect the current country's diplomatic context.",
                (("RELATIONS", True),),
                arrow_target="hud.relations",
            ),
            TutorialStep(
                "Inspect Relations",
                "Choose two countries to inspect their directed relationship.",
                (("RELATIONS", True),),
                auto_advance=False,
            ),
            TutorialStep(
                "Move the window",
                "Drag the Relations title bar to reposition the window, then continue.",
                (("RELATIONS", True),),
                auto_advance=False,
            ),
            TutorialStep(
                "Close Relations",
                "Close the Relations window using its title bar.",
                (("RELATIONS", False),),
                arrow_target="relations.panel.close",
            ),
            TutorialStep(
                "Open Country Information",
                "Open More Info from the main bar to inspect the selected country.",
                (("COUNTRY_MORE_INFO", True),),
                arrow_target="hud.more_info",
            ),
            TutorialStep(
                "Close Country Information",
                "Close Country Information to return to the main bar.",
                (("COUNTRY_MORE_INFO", False),),
                arrow_target="country_more_info.panel.close",
            ),
            TutorialStep(
                "Advisor settings",
                "The advisor button shows the current availability of delegation.",
                arrow_target="hud.advisor",
            ),
            TutorialStep(
                "History",
                "Open History to inspect recorded changes and graphs for countries and their indicators.",
                arrow_target="hud.history",
            ),
            TutorialStep(
                "Messages",
                "Mail contains dispatches and other messages that may lead to further details or actions.",
                arrow_target="hud.mail",
            ),
            TutorialStep(
                "World events",
                "The ticker shows the selected region and country finances.",
                arrow_target="hud.ticker",
            ),
            TutorialStep(
                "Event details",
                "Open News to inspect reports and filter them by category.",
                arrow_target="hud.ticker",
            ),
            TutorialStep(
                "Event filters",
                "The event feed can filter political, economic, military and demographic events.",
                arrow_target="hud.ticker",
            ),
            TutorialStep(
                "Event feed",
                "Use the news button to open or close the event feed.",
                arrow_target="hud.news",
            ),
            TutorialStep(
                "Game date",
                "The main bar shows the current game date and time.",
                arrow_target="hud.date",
                fallback_arrow_target="hud.clock",
            ),
            TutorialStep(
                "Ready to play",
                "F1 opens controls and these guided tours. This guide does not recreate the source game's scripted tutorial scenario.",
            ),
        ),
    ),
    "military": (
        "MILITARY TUTORIAL",
        (
            TutorialStep(
                "Open Military",
                "Use the Military button at the lower left. The panel summarizes conventional forces and the strategic programs supported by OpenPower.",
                (("MIL", True),),
                arrow_target="hud.panel.mil",
            ),
            TutorialStep(
                "Inspect forces",
                "Open the unit list to inspect your groups. Close it before continuing; foreign forces expose only aggregate information.",
                (("MIL", True), ("UNIT_LIST", True)),
                arrow_target="military.open_unit_list",
            ),
            TutorialStep(
                "Fund research",
                "Close the unit list and open Research to inspect available research levels.",
                (("UNIT_LIST", False), ("UNIT_RESEARCH", True)),
                arrow_target="military.open_research",
            ),
            TutorialStep(
                "Create designs",
                "Close Unit Research, then open Unit Design to inspect supported roles and capability profiles.",
                (("UNIT_RESEARCH", False), ("UNIT_DESIGN", True)),
                arrow_target="military.open_design",
            ),
            TutorialStep(
                "Place production orders",
                "Close Unit Design, then open Unit Production to review a design, quantity, and the OpenPower estimate.",
                (("UNIT_DESIGN", False), ("UNIT_PRODUCTION", True)),
                arrow_target="military.open_production",
            ),
            TutorialStep(
                "Train and deploy reserves",
                "Close Unit Production, then open Reserves to inspect eligible groups and their supported deployment actions.",
                (("UNIT_PRODUCTION", False), ("UNIT_RESERVES", True)),
                arrow_target="military.open_reserves",
            ),
            TutorialStep(
                "Manage units",
                "Close Reserves and open the unit list to inspect training and marketplace actions.",
                (("UNIT_RESERVES", False), ("UNIT_LIST", True)),
                arrow_target="military.open_unit_list",
            ),
            TutorialStep(
                "Review conflicts",
                "Close the unit list, then open War List to inspect current OpenPower conflict data and supported actions.",
                (("UNIT_LIST", False), ("WAR_LIST", True)),
                arrow_target="military.open_war_list",
            ),
        ),
    ),
}
