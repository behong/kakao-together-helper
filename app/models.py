from dataclasses import dataclass, field
from enum import Enum


class AuthStatus(str, Enum):
    LOGGED_IN = "logged_in"
    LOGGED_OUT = "logged_out"
    UNKNOWN = "unknown"


class CampaignStatus(str, Enum):
    ELIGIBLE = "eligible"
    ALREADY_PARTICIPATED = "already_participated"
    CLOSED = "closed"
    UNKNOWN = "unknown"


class Outcome(str, Enum):
    CONFIRMED = "confirmed"
    SKIPPED = "skipped"
    UNKNOWN = "unknown"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ManualAction(str, Enum):
    NEXT = "next"
    BATCH = "batch"
    STOP = "stop"
    RESTRICTED = "restricted"


@dataclass(frozen=True)
class Campaign:
    id: str
    url: str
    title: str = "User supplied campaign"
    status: CampaignStatus = CampaignStatus.UNKNOWN


@dataclass(frozen=True)
class ParticipationResult:
    campaign_id: str
    outcome: Outcome
    reason: str = ""


@dataclass(frozen=True)
class RunSummary:
    total: int = 0
    opened: int = 0
    confirmed: int = 0
    skipped: int = 0
    unknown: int = 0
    failed: int = 0
    cancelled: int = 0
    stopped: bool = False
    error: bool = False
    results: tuple[ParticipationResult, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class RunnerEvent:
    kind: str
    message: str
    campaign: Campaign | None = None
    summary: RunSummary | None = None
    campaigns: tuple[Campaign, ...] = field(default_factory=tuple)
