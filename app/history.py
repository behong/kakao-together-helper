"""Read the official donation-history screen; never call private APIs."""
import re
from dataclasses import dataclass
from datetime import date
from time import monotonic
from urllib.parse import urlsplit

from .campaigns import OFFICIAL_DONATIONS_URL, normalize_campaign_url
from .errors import AccessRestrictedError, ConfigurationError, StopRequested


@dataclass(frozen=True)
class HistoryResult:
    cheered_ids: frozenset[str]
    years: tuple[int, ...]


class HistoryService:
    @staticmethod
    def read(browser, targets: set[str], should_stop=lambda: False, progress=None) -> HistoryResult:
        # load-state events are cached for the document; they do not prove that
        # a React tab/year/More update has completed. Track UI-triggered fetches.
        pending = set()
        activity = [monotonic()]
        failed = []

        def requested(request):
            if request.resource_type in ('fetch', 'xhr', 'document') and urlsplit(request.url).hostname == 'together.kakao.com':
                pending.add(request)
                activity[0] = monotonic()

        def finished(request):
            if request in pending:
                pending.discard(request)
                activity[0] = monotonic()

        def request_failed(request):
            if request in pending:
                failed.append(True)
            finished(request)

        def response_received(response):
            if response.request in pending and response.status >= 400:
                failed.append(True)

        def wait_ui():
            started = monotonic()
            while True:
                if should_stop():
                    raise StopRequested()
                browser.check_guard()
                browser.pump_events(100)
                if failed:
                    raise ConfigurationError('참여 내역 요청이 실패해 목록을 등록하지 않았습니다.')
                now = monotonic()
                if not pending and now - activity[0] >= .5 and now - started >= .7:
                    return
                if now - started >= 15:
                    raise ConfigurationError('참여 내역 화면의 갱신 완료를 확인하지 못했습니다.')

        listeners = [('request', requested), ('requestfinished', finished), ('requestfailed', request_failed), ('response', response_received)]
        for event, callback in listeners:
            browser.context.on(event, callback)
        try:
            return HistoryService._read_pages(browser, targets, should_stop, progress, wait_ui)
        finally:
            for event, callback in listeners:
                browser.context.remove_listener(event, callback)

    @staticmethod
    def _read_pages(browser, targets, should_stop, progress, wait_ui) -> HistoryResult:
        """Match only visible '응원 참여' rows, including ordinary More pages.

        Only candidate IDs are retained. Amounts, dates and names are not saved.
        Only the current and previous calendar years in the menu are read.
        """
        started = monotonic()
        page = browser.page
        found = set()
        checked_years = []

        def check():
            if should_stop():
                raise StopRequested()
            browser.check_guard()
            address = urlsplit(page.url)
            if address.hostname == 'accounts.kakao.com':
                raise AccessRestrictedError('Login expired while reading participation history.')
            if address.scheme != 'https' or address.netloc != 'together.kakao.com' or address.path.rstrip('/') != '/my/donations':
                raise ConfigurationError('The official participation-history screen is no longer open.')
            if monotonic() - started > 300:
                raise ConfigurationError('참여 내역 확인이 5분 안에 끝나지 않아 목록을 등록하지 않았습니다.')

        def settled():
            check()
            wait_ui()
            check()

        browser.navigate(OFFICIAL_DONATIONS_URL)
        settled()
        participation = page.locator('button').filter(has_text=re.compile(r'^\s*참여\s*$'))
        if participation.count() != 1 or not participation.is_visible():
            raise ConfigurationError('참여 내역의 참여 탭을 확인하지 못했습니다.')
        if participation.get_attribute('data-state') != 'on':
            participation.click()
            settled()
        if participation.get_attribute('data-state') != 'on':
            raise ConfigurationError('참여 내역 탭 선택을 확인하지 못했습니다.')

        year_button = page.locator('button:visible').filter(has_text=re.compile(r'^\s*[0-9]{4}\s*$'))
        if year_button.count() != 1:
            raise ConfigurationError('참여 내역의 연도 선택을 확인하지 못했습니다.')
        year_button.click()
        menu = page.get_by_role('menuitem')
        menu.first.wait_for(state='visible', timeout=5000)
        years = []
        for item in menu.all():
            value = item.get_attribute('data-tiara-id')
            if value and re.fullmatch(r'[0-9]{4}', value):
                years.append(int(value))
        if not years or len(years) != len(set(years)):
            raise ConfigurationError('참여 내역의 제공 연도 범위를 확인하지 못했습니다.')
        current_year = date.today().year
        years = sorted((year for year in years if year in (current_year, current_year - 1)), reverse=True)
        if set(years) != {current_year, current_year - 1}:
            raise ConfigurationError('참여 내역에서 올해와 작년을 모두 확인하지 못했습니다.')

        for index, year in enumerate(years):
            check()
            if index:
                year_button.click()
            page.get_by_role('menuitem', name=str(year), exact=True).click()
            settled()
            if year_button.inner_text().strip() != str(year):
                raise ConfigurationError('참여 내역의 선택 연도를 확인하지 못했습니다.')
            previous_count = -1
            while True:
                check()
                # Each donation card has one title link inside its border row.
                records = page.locator('a[href*="/fundraisings/"]').evaluate_all('''links => links
                    .filter(a => /^\\/fundraisings\\/[0-9]+(?:\\/story)?\\/?$/.test(new URL(a.href).pathname)
                        && a.getClientRects().length && getComputedStyle(a).visibility !== 'hidden')
                    .map(a => {
                        const row = a.closest('div.border-b');
                        const labels = row ? [...row.querySelectorAll('span')].map(s => s.innerText.trim()) : [];
                        const kinds = ['응원 참여','댓글 참여','공유 참여','쿠폰 참여','직접결제','매달결제'];
                        return {url:a.href, kind:labels.find(s => kinds.includes(s)) || '',
                            cancelled:!!row?.querySelector('.line-through')};
                    })''')
                for record in records:
                    if not record['kind']:
                        raise ConfigurationError('참여 내역의 참여 종류를 구분하지 못했습니다.')
                    if record['kind'] != '응원 참여' or record['cancelled']:
                        continue
                    try:
                        campaign_id = normalize_campaign_url(record['url']).rsplit('/', 1)[1]
                    except ConfigurationError:
                        raise ConfigurationError('응원 내역의 모금함 주소를 확인하지 못했습니다.') from None
                    if campaign_id in targets:
                        found.add(campaign_id)
                if progress:
                    progress(f'{year}년 내역 {len(records)}건 확인 · 이미 응원 {len(found)}개 대조')
                check()
                if found == targets:
                    return HistoryResult(frozenset(found), tuple(checked_years + [year]))

                count_label = page.get_by_text('기부 건수', exact=True)
                if count_label.count() != 1:
                    raise ConfigurationError('참여 내역의 전체 건수를 확인하지 못했습니다.')
                count_text = count_label.locator('..').locator(':scope > div').last.inner_text().strip()
                if not re.fullmatch(r'[0-9,]+건', count_text):
                    raise ConfigurationError('참여 내역의 건수 표시가 예상과 다릅니다.')
                expected_count = int(count_text[:-1].replace(',', ''))
                more = page.locator('button').filter(has_text=re.compile(r'^\s*더보기\s*$'))
                if more.count() == 0:
                    if len(records) != expected_count:
                        raise ConfigurationError('참여 내역이 전부 표시되지 않아 목록을 등록하지 않았습니다.')
                    break
                if more.count() != 1 or not more.is_enabled() or len(records) <= previous_count:
                    raise ConfigurationError('참여 내역 더보기 진행을 확인하지 못했습니다.')
                previous_count = len(records)
                more.click()
                settled()
            checked_years.append(year)
        return HistoryResult(frozenset(found), tuple(checked_years))
