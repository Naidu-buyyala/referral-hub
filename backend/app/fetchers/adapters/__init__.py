from app.fetchers.adapters.custom_companies import (
    AtlassianFetcher,
    FlipkartFetcher,
    GoldmanSachsFetcher,
    IntuitFetcher,
    PhonePeFetcher,
    TurboHireAdapter,
    UberFetcher,
)
from app.fetchers.adapters.eightfold import EightfoldAdapter
from app.fetchers.adapters.greenhouse import GreenhouseAdapter
from app.fetchers.adapters.lever import LeverAdapter
from app.fetchers.adapters.oracle_cloud import OracleCloudAdapter
from app.fetchers.adapters.phenom import PhenomAdapter
from app.fetchers.adapters.smartrecruiters import SmartRecruitersAdapter
from app.fetchers.adapters.workday import WorkdayAdapter

__all__ = [
    "AtlassianFetcher",
    "EightfoldAdapter",
    "FlipkartFetcher",
    "GoldmanSachsFetcher",
    "GreenhouseAdapter",
    "IntuitFetcher",
    "LeverAdapter",
    "OracleCloudAdapter",
    "PhenomAdapter",
    "PhonePeFetcher",
    "SmartRecruitersAdapter",
    "TurboHireAdapter",
    "UberFetcher",
    "WorkdayAdapter",
]
