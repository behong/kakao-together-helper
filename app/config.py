import json
from dataclasses import dataclass, fields
from pathlib import Path
from .errors import ConfigurationError
from .policy import PolicyGate


@dataclass(frozen=True)
class Config:
    mode: str = "manual"
    headless: bool = False
    navigation_timeout_ms: int = 30000
    max_discovery_pages: int | None = None
    max_campaigns: int | None = None
    save_diagnostic_logs: bool = False

    def __post_init__(self) -> None:
        PolicyGate.check(self.mode)
        if type(self.headless) is not bool or self.headless:
            raise ConfigurationError("A visible browser is required.")
        if type(self.save_diagnostic_logs) is not bool or self.save_diagnostic_logs:
            raise ConfigurationError("Diagnostic file logging is unavailable in this phase.")
        for name, low, high in (
            ("navigation_timeout_ms", 1000, 120000),
        ):
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ConfigurationError("A configuration number is outside its supported range.")
        for name in ('max_discovery_pages', 'max_campaigns'):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or value < 1):
                raise ConfigurationError('Optional collection limits must be positive integers or null.')


def load_config(path: str | Path | None = None) -> Config:
    if path is None:
        return Config()
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        allowed = {f.name for f in fields(Config)}
        if not isinstance(data, dict) or set(data) - allowed:
            raise ConfigurationError("Configuration contains unsupported fields.")
        return Config(**data)
    except ConfigurationError:
        raise
    except (OSError, ValueError, TypeError):
        raise ConfigurationError("Configuration could not be read or is invalid.") from None
