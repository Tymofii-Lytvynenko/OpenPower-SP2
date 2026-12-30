"""Registration entry point for the independent OpenPower-SP2 total conversion."""

from __future__ import annotations

from sp2.schema import SP2_SCHEMAS
from sp2.systems.sp2_budget_system import SP2BudgetSystem
from sp2.systems.sp2_clock_system import SP2ClockSystem
from sp2.systems.sp2_country_economy_system import SP2CountryEconomySystem
from sp2.systems.sp2_covert import SP2CovertSystem
from sp2.systems.sp2_demographics_system import SP2DemographicsSystem
from sp2.systems.sp2_diplomacy import SP2DiplomacySystem
from sp2.systems.sp2_imf_system import SP2IMFSystem
from sp2.systems.sp2_market_system import SP2MarketSystem
from sp2.systems.sp2_migration_system import SP2MigrationSystem
from sp2.systems.sp2_military import SP2MilitarySystem
from sp2.systems.sp2_politics_system import SP2PoliticsSystem
from sp2.systems.sp2_rankings_system import SP2RankingsSystem
from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem
from src.shared.capabilities import CapabilityProvider
from src.shared.headless import (
    SESSION_PROVIDER,
    HeadlessServices,
    InteractiveSession,
    SessionProvider,
    SessionRequest,
)
from src.shared.mod_api import ModContribution, feature, mod


def _start(request: SessionRequest, services: HeadlessServices) -> InteractiveSession:
    # World import is only needed for an interactive launch, never system discovery.
    from sp2.interactive import start

    return start(request, services)


def contribute() -> ModContribution:
    return mod(
        capability_specs=SESSION_PROVIDER,
        capability_providers=CapabilityProvider(
            SESSION_PROVIDER.id, SessionProvider(_start), provider_id="sp2.session"
        ),
        features=[
            feature(
                SP2ClockSystem,
                SP2SchedulerSystem,
                SP2RankingsSystem,
                feature_id="sp2.core",
                schemas=SP2_SCHEMAS,
            ),
            feature(
                SP2MarketSystem,
                feature_id="sp2.market",
                dependencies=("sp2.core",),
            ),
            feature(
                SP2IMFSystem,
                feature_id="sp2.imf",
                dependencies=("sp2.core", "sp2.market"),
            ),
            feature(
                SP2BudgetSystem,
                feature_id="sp2.budget",
                dependencies=("sp2.core", "sp2.market", "sp2.imf"),
            ),
            feature(
                SP2MigrationSystem,
                feature_id="sp2.migration",
                dependencies=("sp2.core", "sp2.market", "sp2.imf", "sp2.budget"),
            ),
            feature(
                SP2DemographicsSystem,
                SP2CountryEconomySystem,
                feature_id="sp2.demographics",
                dependencies=("sp2.core", "sp2.market", "sp2.imf", "sp2.budget", "sp2.migration"),
            ),
            feature(
                SP2PoliticsSystem,
                feature_id="sp2.politics",
                dependencies=("sp2.core", "sp2.market", "sp2.imf", "sp2.budget", "sp2.migration", "sp2.demographics"),
            ),
            feature(
                SP2DiplomacySystem,
                feature_id="sp2.diplomacy",
                dependencies=(
                    "sp2.core",
                    "sp2.market",
                    "sp2.imf",
                    "sp2.budget",
                    "sp2.migration",
                    "sp2.demographics",
                    "sp2.politics",
                ),
            ),
            feature(
                SP2MilitarySystem,
                SP2CovertSystem,
                feature_id="sp2.military",
                dependencies=(
                    "sp2.core",
                    "sp2.market",
                    "sp2.imf",
                    "sp2.budget",
                    "sp2.migration",
                    "sp2.demographics",
                    "sp2.politics",
                    "sp2.diplomacy",
                ),
            ),
        ]
    )
