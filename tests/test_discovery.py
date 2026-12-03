from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.auth import AuthService
from app.campaigns import CampaignService, DiscoveryResult, OFFICIAL_LIST_URL, OFFICIAL_MY_URL
from app.history import HistoryService, HistoryResult
from app.config import Config
from app.errors import AccessRestrictedError, ConfigurationError, StopRequested
from app.models import AuthStatus, Campaign, ManualAction
from app.runner import Runner

URL = 'https://together.kakao.com/fundraisings/1'
OTHER = 'https://together.kakao.com/fundraisings/2'


class Page:
    url = OFFICIAL_LIST_URL
    def __init__(self, records=None):
        self.records = records or []
        self.markers = set()
        self.scrolls = 0
    def locator(self, selector):
        assert selector == 'a[href]'
        return SimpleNamespace(evaluate_all=lambda _script: self.records)
    def evaluate(self, _script):
        if 'scrollTo' in _script:
            self.scrolls += 1
        else:
            return {'height': 100, 'bottom': True}
    def get_by_role(self, role, *, name, exact):
        assert exact
        return SimpleNamespace(is_visible=lambda: (role, name) in self.markers)


class Browser:
    def __init__(self, page):
        self.page = page
        self.urls = []
        self.restricted = False
        self.closed = False
    def check_guard(self):
        if self.restricted:
            raise AccessRestrictedError('Restricted fixture')
    def pump_events(self, _milliseconds):
        self.check_guard()
    def navigate(self, url):
        self.urls.append(url)
        self.page.url = url
    def __enter__(self):
        return self
    def __exit__(self, *_):
        self.closed = True


@pytest.fixture
def quick_clock(monkeypatch):
    ticks = iter(range(1000))
    monkeypatch.setattr('app.campaigns.monotonic', lambda: next(ticks))


def test_discovery_dedupes_official_links_and_keeps_status_unknown(quick_clock):
    page = Page([
        {'url': URL+'/story', 'title': '  First\n campaign  '},
        {'url': URL, 'title': 'Duplicate'},
        {'url': 'https://evil.test/fundraisings/2', 'title': 'Ignore'},
        {'url': OFFICIAL_LIST_URL, 'title': 'Navigation'},
        {'url': OTHER+'/story', 'title': 'Second'},
    ])
    result = CampaignService.discover(Browser(page), limit=2)
    assert [c.url for c in result.campaigns] == [URL, OTHER]
    assert result.campaigns[0].title == 'First campaign'
    assert all(c.status.value == 'unknown' for c in result.campaigns)
    assert result.truncated and result.rounds == 1
    assert not page.scrolls


def test_empty_layout_is_error_and_scroll_is_bounded(quick_clock):
    page = Page()
    with pytest.raises(ConfigurationError, match='No campaign links'):
        CampaignService.discover(Browser(page), max_pages=2)
    assert page.scrolls <= 1


def test_explicit_collection_limit_still_supported(quick_clock):
    records = [
        {'url': f'https://together.kakao.com/fundraisings/{index}', 'title': str(index)}
        for index in range(1, 102)
    ]
    config = Config(max_campaigns=100)
    result = CampaignService.discover(Browser(Page(records)), limit=config.max_campaigns)
    assert len(result.campaigns) == 100
    assert result.campaigns[-1].id == '100'
    assert len(CampaignService.from_urls([c.url for c in result.campaigns])) == 100
    with pytest.raises(ConfigurationError, match='Too many campaigns'):
        CampaignService.from_urls([r['url'] for r in records[:101]], limit=100)


def test_default_discovery_collects_beyond_100_until_stable_bottom(quick_clock):
    page = Page([{'url': f'https://together.kakao.com/fundraisings/{i}'} for i in range(1, 251)])
    config = Config()
    assert config.max_campaigns is None and config.max_discovery_pages is None
    result = CampaignService.discover(Browser(page))
    assert len(result.campaigns) == 250 and not result.truncated
    assert len(CampaignService.from_urls([c.url for c in result.campaigns])) == 250


@pytest.mark.parametrize('url', ['https://evil.test/fundraisings/now', URL, 'http://together.kakao.com/fundraisings/now'])
def test_discovery_rejects_wrong_page(url):
    page = Page()
    page.url = url
    with pytest.raises(ConfigurationError):
        CampaignService.discover(Browser(page))


def test_discovery_stop_and_restriction_prevent_dom_read():
    browser = Browser(Page())
    browser.page.locator = Mock(side_effect=AssertionError('Must not read'))
    with pytest.raises(StopRequested):
        CampaignService.discover(browser, should_stop=lambda: True)
    browser.restricted = True
    with pytest.raises(AccessRestrictedError):
        CampaignService.discover(browser)


def test_stop_from_progress_does_not_register_partial_success(quick_clock):
    browser = Browser(Page([{'url': URL, 'title': 'One'}]))
    stopped = []
    with pytest.raises(StopRequested):
        CampaignService.discover(browser, should_stop=lambda: bool(stopped), progress=lambda _: stopped.append(True))
    assert browser.page.scrolls == 0


def test_navigation_away_from_list_does_not_read_personal_pages(quick_clock):
    browser = Browser(Page([{'url': URL, 'title': 'One'}]))
    def leave_list(_result):
        browser.page.url = OFFICIAL_MY_URL
    with pytest.raises(ConfigurationError, match='no longer open'):
        CampaignService.discover(browser, progress=leave_list)


def test_auth_requires_both_verified_markers_on_exact_official_mypage():
    page = Page()
    page.url = OFFICIAL_MY_URL
    browser = Browser(page)
    page.markers = {('button', '로그아웃')}
    assert AuthService.check_status(browser) is AuthStatus.UNKNOWN
    page.markers.add(('heading', '마이페이지'))
    assert AuthService.check_status(browser) is AuthStatus.LOGGED_IN
    page.url = OFFICIAL_LIST_URL
    assert AuthService.check_status(browser) is AuthStatus.UNKNOWN
    page.url = 'https://evil.test/my'
    assert AuthService.check_status(browser) is AuthStatus.UNKNOWN


def test_login_page_is_logged_out_not_success():
    page = Page()
    page.url = 'https://accounts.kakao.com/login/'
    page.markers.add(('button', '로그인'))
    assert AuthService.check_status(Browser(page)) is AuthStatus.LOGGED_OUT


def test_login_wait_observes_transition_without_manual_success_claim(monkeypatch):
    statuses = iter([AuthStatus.UNKNOWN, AuthStatus.LOGGED_OUT, AuthStatus.LOGGED_IN])
    monkeypatch.setattr(AuthService, 'check_status', lambda _browser: next(statuses))
    observed = []
    assert AuthService.wait_for_manual_login(Browser(Page()), on_status=observed.append) is AuthStatus.LOGGED_IN
    assert observed == [AuthStatus.UNKNOWN, AuthStatus.LOGGED_OUT, AuthStatus.LOGGED_IN]


def test_login_wait_can_stop_and_timeout():
    with pytest.raises(StopRequested):
        AuthService.wait_for_manual_login(Browser(Page()), should_stop=lambda: True)
    with pytest.raises(ConfigurationError):
        AuthService.wait_for_manual_login(Browser(Page()), timeout_seconds=0)


def test_runner_discovers_after_login_and_waits_for_review(monkeypatch):
    browser = Browser(Page())
    events = []
    monkeypatch.setattr(AuthService, 'wait_for_manual_login', lambda *_args, **_kw: AuthStatus.LOGGED_IN)
    monkeypatch.setattr(CampaignService, 'discover', lambda *_args, **_kw: DiscoveryResult((Campaign('1', URL),), True, 1))
    monkeypatch.setattr(HistoryService, 'read', lambda *_args, **_kwargs: HistoryResult(frozenset(), (2026,)))
    def interact(event, _browser):
        if event.kind == 'review':
            assert browser.urls == [OFFICIAL_MY_URL, OFFICIAL_LIST_URL]
            assert any(e.kind == 'discovered' and e.campaigns for e in events)
        return ManualAction.NEXT
    summary = Runner(Config(), browser_factory=lambda _: browser, emit=events.append).run([], discover=True, interact=interact)
    assert browser.urls == [OFFICIAL_MY_URL, OFFICIAL_LIST_URL, URL]
    assert browser.closed and summary.unknown == 1 and not summary.confirmed


def test_runner_failed_login_never_collects(monkeypatch):
    browser = Browser(Page())
    monkeypatch.setattr(AuthService, 'wait_for_manual_login', Mock(side_effect=ConfigurationError('Login unavailable')))
    discovery = Mock(side_effect=AssertionError('Must not collect'))
    monkeypatch.setattr(CampaignService, 'discover', discovery)
    summary = Runner(Config(), browser_factory=lambda _: browser).run([], discover=True, interact=lambda *_: ManualAction.NEXT)
    assert summary.error and browser.closed
    discovery.assert_not_called()
