import json
import os
from time import sleep
from pathlib import Path

import pytest

from app.browser import BrowserManager
from app.campaigns import OFFICIAL_DONATIONS_URL
from app.campaigns import CampaignService, OFFICIAL_LIST_URL
from app.config import Config
from app.errors import ConfigurationError, StopRequested
from app.history import HistoryService

pytestmark = pytest.mark.skipif(os.environ.get('RUN_BROWSER_TESTS') != '1', reason='Opt-in real Chromium fixtures.')
HTML = (Path(__file__).parent/'fixtures/history.html').read_text(encoding='utf-8')
ROWS = {
    '2026': [
        {'id': '1', 'kind': '응원 참여'},
        {'id': '2', 'kind': '댓글 참여'},
        {'id': '3', 'kind': '공유 참여'},
        {'id': '4', 'kind': '직접결제'},
        {'id': '5', 'kind': '응원 참여', 'cancelled': True},
    ],
    '2025': [{'id': '6', 'kind': '응원 참여'}],
    '2024': [{'id': '7', 'kind': '응원 참여'}],
}


@pytest.fixture
def browser(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    with BrowserManager(Config()) as browser:
        yield browser


def serve(browser, rows=ROWS, transform=lambda text: text):
    requests = []
    body = transform(HTML.replace('HISTORY_ROWS', json.dumps(rows)))
    def route(request):
        requests.append(request.request.url)
        request.fulfill(status=200, content_type='text/html; charset=utf-8', body=body)
    browser.context.route('**/*', route)
    return requests


def test_history_uses_current_and_previous_year_with_more_and_excludes_only_cheers(browser):
    requests = serve(browser)
    result = HistoryService.read(browser, {str(i) for i in range(1, 8)})
    assert result.cheered_ids == {'1', '6'}
    assert result.years == (2026, 2025)
    assert browser.page.evaluate('window.selectedYears') == [2026, 2025]
    assert browser.page.evaluate('window.moreClicks') == 2
    assert browser.page.evaluate('window.fixtureClicks') == 0
    assert requests == [OFFICIAL_DONATIONS_URL]


def test_history_can_stop_when_all_candidates_matched(browser):
    serve(browser)
    result = HistoryService.read(browser, {'1'})
    assert result.cheered_ids == {'1'} and result.years == (2026,)
    assert browser.page.evaluate('window.moreClicks') == 0


def test_empty_history_is_read_without_individual_campaign_visits(browser):
    requests = serve(browser, {})
    result = HistoryService.read(browser, {'1'})
    assert not result.cheered_ids and result.years == (2026, 2025)
    assert requests == [OFFICIAL_DONATIONS_URL]


def test_unknown_history_kind_is_not_treated_as_no_prior_cheers(browser):
    serve(browser, {'2026': [{'id': '1', 'kind': 'Unrecognized'}]})
    with pytest.raises(ConfigurationError):
        HistoryService.read(browser, {'1'})


def test_incomplete_history_count_prevents_registration(browser):
    serve(browser, transform=lambda text: text.replace("String(values.length)+'건'", "String(values.length+1)+'건'"))
    with pytest.raises(ConfigurationError):
        HistoryService.read(browser, {'7'})


def test_stop_during_history_read_prevents_next_more_click(browser):
    serve(browser)
    stopped = []
    with pytest.raises(StopRequested):
        HistoryService.read(browser, {'7'}, should_stop=lambda: bool(stopped), progress=lambda _: stopped.append(True))
    assert browser.page.evaluate('window.moreClicks') == 0


def test_campaign_list_scrolls_to_end_without_100_item_cap(browser):
    html = '''<!doctype html><body><main></main><script>
    let shown = 0;
    function append() {
        const stop = Math.min(shown + 60, 275);
        const main = document.querySelector('main');
        while(shown < stop) {
            shown++;
            const a = document.createElement('a');
            a.href='/fundraisings/'+shown;
            a.innerText='Campaign '+shown;
            a.style='display:block;height:30px';
            main.appendChild(a);
        }
    }
    append();
    window.addEventListener('scroll',()=>{
        if(window.scrollY+window.innerHeight>=document.documentElement.scrollHeight-8) append();
    });
    </script>'''
    browser.context.route('**/*', lambda route: route.fulfill(status=200, content_type='text/html', body=html))
    browser.navigate(OFFICIAL_LIST_URL)
    result = CampaignService.discover(browser)
    assert len(result.campaigns) == 275 and not result.truncated
    assert result.campaigns[-1].id == '275'


@pytest.mark.parametrize('status', [200, 500])
def test_more_waits_for_ui_fetch_and_rejects_failed_request(browser, status):
    body = HTML.replace('HISTORY_ROWS', json.dumps(ROWS)).replace(
        'window.moreClicks++; shown+=2; render()',
        "window.moreClicks++; fetch(\\'/fixture-more\\').then(r=>{if(r.ok){shown+=2; render()}})")
    def route(request):
        if request.request.url.endswith('/fixture-more'):
            sleep(.8)
            request.fulfill(status=status, content_type='text/plain', body='Fixture response')
        else:
            request.fulfill(status=200, content_type='text/html; charset=utf-8', body=body)
    browser.context.route('**/*', route)
    if status == 500:
        with pytest.raises(ConfigurationError):
            HistoryService.read(browser, {'7'})
    else:
        assert HistoryService.read(browser, {'7'}).cheered_ids == frozenset()
        assert browser.page.evaluate('window.moreClicks') == 2
