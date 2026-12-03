from dataclasses import dataclass
from .errors import ConfigurationError


@dataclass(frozen=True)
class PolicyDecision:
    status: str = "unknown"
    official_permission_confirmed: bool = False
    batch_requires_explicit_start: bool = True
    reason: str = "Official permission is unverified. A batch requires a separate explicit user start for this run."


class PolicyGate:
    """Keep platform permission separate from the user's per-run batch choice."""

    @staticmethod
    def check(mode: str = "manual") -> PolicyDecision:
        if mode != "manual":
            raise ConfigurationError("Unattended auto mode is unavailable; batch requires a separate user start.")
        return PolicyDecision()
