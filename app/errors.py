"""Only fixed, non-sensitive messages cross the application boundary."""


class AppError(Exception):
    pass


class ConfigurationError(AppError):
    pass


class ProfileBusyError(AppError):
    pass


class BrowserError(AppError):
    pass


class AccessRestrictedError(AppError):
    pass


class StopRequested(AppError):
    pass
