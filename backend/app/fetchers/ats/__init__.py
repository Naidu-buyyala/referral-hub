from app.fetchers.ats.ashby import AshbyATSAdapter
from app.fetchers.ats.atlassian import AtlassianATSAdapter
from app.fetchers.ats.greenhouse import GreenhouseATSAdapter
from app.fetchers.ats.lever import LeverATSAdapter
from app.fetchers.ats.smartrecruiters import SmartRecruitersATSAdapter
from app.fetchers.ats.workable import WorkableATSAdapter
from app.fetchers.ats.zwayam import ZwayamATSAdapter

__all__ = [
    "AshbyATSAdapter",
    "AtlassianATSAdapter",
    "GreenhouseATSAdapter",
    "LeverATSAdapter",
    "SmartRecruitersATSAdapter",
    "WorkableATSAdapter",
    "ZwayamATSAdapter",
]
