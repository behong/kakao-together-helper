from .models import AuthStatus
from .errors import ConfigurationError, StopRequested
from .campaigns import OFFICIAL_HOST
from urllib.parse import urlsplit
from time import monotonic


class AuthService:
    @staticmethod
    def check_status(browser=None) -> AuthStatus:
        if browser is not None:
            browser.check_guard()
            page = browser.page
            address = urlsplit(page.url)
            # Verified rendered UI only. Never inspect cookies, tokens or names.
            if address.scheme == 'https' and address.netloc == OFFICIAL_HOST and address.path.rstrip('/') == '/my':
                if (page.get_by_role('heading', name='마이페이지', exact=True).is_visible()
                        and page.get_by_role('button', name='로그아웃', exact=True).is_visible()):
                    return AuthStatus.LOGGED_IN
            if address.scheme == 'https' and address.netloc == 'accounts.kakao.com' and address.path.rstrip('/') == '/login':
                if page.get_by_role('button', name='로그인', exact=True).is_visible():
                    return AuthStatus.LOGGED_OUT
        return AuthStatus.UNKNOWN

    @staticmethod
    def wait_for_manual_login(browser, should_stop=lambda: False, on_status=None,
                              timeout_seconds=300) -> AuthStatus:
        deadline = monotonic() + timeout_seconds
        previous = None
        while monotonic() < deadline:
            if should_stop():
                raise StopRequested()
            browser.pump_events(200)
            status = AuthService.check_status(browser)
            if status != previous and on_status:
                on_status(status)
            previous = status
            if status is AuthStatus.LOGGED_IN:
                return status
        raise ConfigurationError('Login could not be confirmed within five minutes. Reopen login and check the official screen.')

    @staticmethod
    def manual_login_acknowledged() -> AuthStatus:
        """Acknowledgement does not independently establish authentication."""
        return AuthStatus.UNKNOWN
