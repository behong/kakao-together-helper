import re
from time import monotonic
from urllib.parse import urlsplit

from .models import Campaign, Outcome, ParticipationResult
from .campaigns import normalize_campaign_url
from .errors import AccessRestrictedError, StopRequested

# Observed in the live official UI on 2026-12-02. The asset signature also
# guards against confusing this icon-only button with payment or share buttons.
HEART_SELECTOR = '.floating_button button:has(> i)'
HEART_ASSET = 'https://t1.kakaocdn.net/together_image/common/heart_fundraising.png'


class ParticipationService:
    def __init__(self, browser):
        self.browser = browser
        self._attempted = set()

    def open_for_manual_participation(self, campaign: Campaign) -> None:
        self.browser.navigate(campaign.url)

    @staticmethod
    def manual_result(campaign: Campaign) -> ParticipationResult:
        return ParticipationResult(campaign.id, Outcome.UNKNOWN,
                                   "Manual interaction is not independently verified.")

    def run_automatic(self, campaign: Campaign, should_stop=lambda: False) -> ParticipationResult:
        """One ordinary free-heart UI click at most, with no action retries."""
        def result(outcome, reason):
            return ParticipationResult(campaign.id, outcome, reason)

        def check():
            if should_stop():
                raise StopRequested()
            self.browser.check_guard()
            address = urlsplit(self.browser.page.url)
            if address.hostname == 'accounts.kakao.com':
                raise AccessRestrictedError('Login expired. Batch stopped.')

        def same_campaign():
            try:
                return normalize_campaign_url(self.browser.page.url) == normalize_campaign_url(campaign.url)
            except Exception:
                return False

        def heart_state():
            check()
            candidates = [button for button in self.browser.page.locator(HEART_SELECTOR).all() if button.is_visible()]
            if len(candidates) != 1:
                return None, None
            button = candidates[0]
            state = button.evaluate('''e => {
                const icon = e.querySelector(':scope > i');
                return {image: getComputedStyle(icon).backgroundImage,
                        done: icon.classList.contains('animated'),
                        disabled: e.disabled, text: e.innerText.trim()};
            }''')
            if state['image'] != f'url("{HEART_ASSET}")' or not re.fullmatch(r'[0-9][0-9,]*', state['text']):
                return None, None
            return button, state

        if campaign.id in self._attempted:
            return result(Outcome.SKIPPED, '이번 실행에서 이미 시도한 모금함')
        if should_stop():
            raise StopRequested()
        self.browser.check_guard()
        self.browser.navigate(campaign.url)
        page = self.browser.page
        # Wait for document requests to settle before reading per-account UI;
        # an early server-rendered empty heart is not sufficient evidence.
        try:
            page.wait_for_load_state('networkidle', timeout=8000)
        except Exception:
            check()
            return result(Outcome.UNKNOWN, '화면 로딩을 확인하지 못해 중단')
        check()
        if not same_campaign():
            return result(Outcome.UNKNOWN, '예상한 모금함 화면이 아니어서 중단')
        button, state = heart_state()
        if state is None:
            return result(Outcome.UNKNOWN, '응원 버튼·모금 상태를 확인하지 못해 중단')
        if any(dialog.is_visible() for dialog in page.get_by_role('dialog').all()):
            return result(Outcome.UNKNOWN, '예상하지 못한 안내창이 있어 중단')
        if state['done']:
            return result(Outcome.SKIPPED, '이미 응원한 모금함')
        if state['disabled']:
            return result(Outcome.SKIPPED, '응원 버튼이 비활성화된 모금함')

        native_dialog = []
        def on_dialog(dialog):
            native_dialog.append(True)
            dialog.dismiss()
        page.on('dialog', on_dialog)
        try:
            check()
            self._attempted.add(campaign.id)
            # No payment button, JS API, force click, or retry is used.
            button.click(timeout=5000)
            deadline = monotonic() + 8
            while monotonic() < deadline:
                check()
                if native_dialog:
                    return result(Outcome.UNKNOWN, '예상하지 못한 브라우저 안내창으로 중단')
                if not same_campaign():
                    return result(Outcome.UNKNOWN, '응원 후 다른 화면으로 이동해 중단')
                _, after = heart_state()
                if after is not None and after['done']:
                    for dialog in page.get_by_role('dialog').all():
                        if not dialog.is_visible():
                            continue
                        text = re.sub(r'\s+', '', dialog.inner_text())
                        if '카카오가대신기부완료' in text and '응원참여완료' in text:
                            return result(Outcome.CONFIRMED, '응원 완료 화면 확인')
                self.browser.pump_events(200)
            return result(Outcome.UNKNOWN, '응원 결과를 확인하지 못해 중단 · 재시도 안 함')
        except (AccessRestrictedError, StopRequested):
            raise
        except Exception:
            self.browser.check_guard()
            return result(Outcome.UNKNOWN, '응원 처리 결과가 불명확해 중단 · 재시도 안 함')
        finally:
            page.remove_listener('dialog', on_dialog)
