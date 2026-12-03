import os
from pathlib import Path

import pytest

from app.browser import BrowserManager
from app.config import Config
from app.errors import StopRequested
from app.models import Campaign, CampaignStatus, Outcome
from app.participation import ParticipationService

pytestmark = pytest.mark.skipif(os.environ.get('RUN_BROWSER_TESTS') != '1', reason='Opt-in real Chromium fixtures.')
URL = 'https://together.kakao.com/fundraisings/1'
HTML = (Path(__file__).parent/'fixtures/cheer.html').read_text(encoding='utf-8')


@pytest.fixture
def browser(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    with BrowserManager(Config()) as browser:
        yield browser


def route_fixture(browser, scenario):
    browser.context.route('**/*', lambda route: route.fulfill(
        status=200, content_type='text/html; charset=utf-8', body=HTML.replace('SCENARIO', scenario)))


def test_real_heart_click_and_verified_success_only(browser):
    route_fixture(browser, 'ready')
    service = ParticipationService(browser)
    result = service.run_automatic(Campaign('1', URL))
    assert result.outcome == Outcome.CONFIRMED
    assert browser.page.evaluate('window.cheerClicks') == 1
    assert browser.page.evaluate('window.paymentClicks + window.shareClicks') == 0
    assert service.run_automatic(Campaign('1', URL)).outcome == Outcome.SKIPPED
    assert browser.page.evaluate('window.cheerClicks') == 1


@pytest.mark.parametrize('scenario,expected', [('already',Outcome.SKIPPED), ('disabled',Outcome.SKIPPED), ('unknown',Outcome.UNKNOWN),
    ('already-overlay',Outcome.UNKNOWN),('disabled-overlay',Outcome.UNKNOWN)])
def test_real_ineligible_or_unknown_never_clicks(browser, scenario, expected):
    route_fixture(browser, scenario)
    assert ParticipationService(browser).run_automatic(Campaign('1', URL)).outcome == expected
    assert browser.page.evaluate('window.cheerClicks + window.paymentClicks + window.shareClicks') == 0


def test_real_click_without_completion_dialog_is_unknown_no_retry(browser, monkeypatch):
    route_fixture(browser, 'no-result')
    ticks=iter(range(0,100,5))
    monkeypatch.setattr('app.participation.monotonic',lambda:next(ticks))
    assert ParticipationService(browser).run_automatic(Campaign('1',URL)).outcome == Outcome.UNKNOWN
    assert browser.page.evaluate('window.cheerClicks') == 1


def test_real_native_dialog_is_dismissed_and_stops(browser):
    route_fixture(browser,'alert')
    assert ParticipationService(browser).run_automatic(Campaign('1',URL)).outcome == Outcome.UNKNOWN
    assert browser.page.evaluate('window.cheerClicks') == 1


def test_real_stop_before_action_does_not_navigate(browser):
    with pytest.raises(StopRequested):
        ParticipationService(browser).run_automatic(Campaign('1',URL),should_stop=lambda:True)
    assert browser.page.url == 'about:blank'


@pytest.mark.parametrize('scenario,expected', [
    ('ready', CampaignStatus.ELIGIBLE),
    ('already', CampaignStatus.ALREADY_PARTICIPATED),
    ('disabled', CampaignStatus.CLOSED),
    ('unknown', CampaignStatus.UNKNOWN),
    ('already-overlay', CampaignStatus.UNKNOWN),
    ('disabled-overlay', CampaignStatus.UNKNOWN),
])
def test_registration_inspects_without_any_click(browser, scenario, expected):
    route_fixture(browser, scenario)
    service = ParticipationService(browser)
    status, reason = service.inspect_campaign(Campaign('1', URL))
    assert status == expected and reason
    assert browser.page.evaluate('window.cheerClicks + window.paymentClicks + window.shareClicks') == 0
    assert not service._attempted


def test_preflight_eligibility_is_rechecked_if_participated_before_batch(browser):
    route_fixture(browser, 'ready')
    service = ParticipationService(browser)
    assert service.inspect_campaign(Campaign('1', URL))[0] == CampaignStatus.ELIGIBLE
    browser.context.unroute('**/*')
    route_fixture(browser, 'already')
    assert service.run_automatic(Campaign('1', URL)).outcome == Outcome.SKIPPED
    assert browser.page.evaluate('window.cheerClicks') == 0
