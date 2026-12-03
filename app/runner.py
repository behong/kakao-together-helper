from collections.abc import Callable
from collections import Counter
from dataclasses import replace
from threading import Event, Lock
from .browser import BrowserManager
from .campaigns import CampaignService, OFFICIAL_LIST_URL, OFFICIAL_MY_URL
from .auth import AuthService
from .config import Config
from .errors import AccessRestrictedError, AppError, StopRequested
from .models import AuthStatus, CampaignStatus, ManualAction, Outcome, ParticipationResult, RunnerEvent, RunSummary
from .participation import ParticipationService
from .policy import PolicyGate

Interaction = Callable[[RunnerEvent, BrowserManager], ManualAction]


class Runner:
    def __init__(self, config: Config, *, browser_factory=BrowserManager,
                 emit: Callable[[RunnerEvent], None] | None = None,
                 service_factory=ParticipationService):
        self.config = config
        self.browser_factory = browser_factory
        self.emit = emit or (lambda event: None)
        self.service_factory = service_factory
        self._stop = Event()
        self._restriction = Event()
        self._running = Lock()
        self._summary = RunSummary()

    def request_stop(self) -> None:
        self._stop.set()

    def request_restriction(self) -> None:
        self._restriction.set()

    def get_summary(self) -> RunSummary:
        return self._summary

    def _check_stop(self) -> None:
        if self._restriction.is_set():
            raise AccessRestrictedError('Restriction or login issue reported. Run stopped.')
        if self._stop.is_set():
            raise StopRequested()

    def run(self, urls: list[str], *, interact: Interaction, login: bool = False,
            discover: bool = False, batch: bool = False) -> RunSummary:
        """Own all browser work on the calling thread; callbacks must pump events.

        Prompt event kinds are login, list, campaign. NEXT acknowledges only;
        STOP cancels remaining work; RESTRICTED stops without retry. The emit
        callback receives state/current/result/error/summary events for a GUI queue.
        """
        if not self._running.acquire(blocking=False):
            raise AppError("A run is already in progress.")
        # A new run reuses no result counters, and honours a pre-start stop request.
        results: list[ParticipationResult] = []
        opened = 0
        campaigns = []
        current = None
        stopped = False
        errored = False
        batch_started = False
        in_flight = False
        authenticated = False
        service = None
        self._summary = RunSummary()

        def update() -> None:
            self._summary = RunSummary(
                total=len(campaigns), opened=opened,
                confirmed=sum(r.outcome == Outcome.CONFIRMED for r in results),
                skipped=sum(r.outcome == Outcome.SKIPPED for r in results),
                unknown=sum(r.outcome == Outcome.UNKNOWN for r in results),
                failed=sum(r.outcome == Outcome.FAILED for r in results),
                cancelled=sum(r.outcome == Outcome.CANCELLED for r in results),
                stopped=stopped, error=errored, results=tuple(results))

        def prompt(kind: str, message: str, browser, *, allow_batch=False) -> ManualAction:
            self._check_stop()
            action = interact(RunnerEvent(kind, message, current, self._summary,
                                         tuple(campaigns)), browser)
            browser.check_guard()
            if action == ManualAction.RESTRICTED:
                raise AccessRestrictedError("Restriction, CAPTCHA, or login issue reported. Stop this run and inspect the official UI.")
            if action != ManualAction.NEXT and not (allow_batch and action == ManualAction.BATCH):
                self.request_stop()
            self._check_stop()
            return action

        def interrupted():
            self._check_stop()
            return False

        def verify_login(browser):
            self._check_stop()
            self.emit(RunnerEvent('auth', 'checking'))
            self._check_stop()
            browser.navigate(OFFICIAL_MY_URL)
            status = AuthService.wait_for_manual_login(browser, should_stop=interrupted,
                on_status=lambda status: self.emit(RunnerEvent('auth', status.value)))
            self._check_stop()
            if status != AuthStatus.LOGGED_IN:
                raise AccessRestrictedError('Authentication could not be confirmed. Run stopped.')

        try:
            PolicyGate.check(self.config.mode)
            campaigns = CampaignService.from_urls(urls, self.config.max_campaigns)
            update()
            self._check_stop()
            self.emit(RunnerEvent("state", "Official policy UNKNOWN. Batch requires a separate explicit start."))
            self._check_stop()
            with self.browser_factory(self.config) as browser:
                self._check_stop()
                if discover:
                    verify_login(browser)
                    authenticated = True
                    self._check_stop()
                    browser.navigate(OFFICIAL_LIST_URL)
                    self.emit(RunnerEvent('collecting', 'Reading official campaign list.'))
                    found = CampaignService.discover(browser, max_pages=self.config.max_discovery_pages,
                        limit=self.config.max_campaigns, should_stop=interrupted,
                        progress=lambda result: self.emit(RunnerEvent('discovery_progress',
                            str(len(result.campaigns)))))
                    self._check_stop()
                    service = self.service_factory(browser)
                    counts = Counter()
                    eligible = []
                    self.emit(RunnerEvent('filtering', f'후보 {len(found.campaigns)}개 · 응원 상태 확인 중'))
                    for index, candidate in enumerate(found.campaigns, 1):
                        self._check_stop()
                        status, reason = service.inspect_campaign(candidate, should_stop=interrupted)
                        self._check_stop()
                        counts[status] += 1
                        if status == CampaignStatus.ELIGIBLE:
                            eligible.append(replace(candidate, status=status))
                        self.emit(RunnerEvent('filter_progress',
                            f'확인 {index}/{len(found.campaigns)}개 · 미응원 {len(eligible)}개 · '
                            f'이미 응원 {counts[CampaignStatus.ALREADY_PARTICIPATED]}개 · '
                            f'비활성 {counts[CampaignStatus.CLOSED]}개 · 확인 불가 {counts[CampaignStatus.UNKNOWN]}개 · {reason}',
                            candidate))
                    campaigns = eligible
                    update()
                    self.emit(RunnerEvent('discovered',
                        f'후보 {len(found.campaigns)}개 · 미응원 {len(eligible)}개 등록 · '
                        f'이미 응원 {counts[CampaignStatus.ALREADY_PARTICIPATED]}개 제외 · '
                        f'비활성 {counts[CampaignStatus.CLOSED]}개 제외 · 확인 불가 {counts[CampaignStatus.UNKNOWN]}개 제외',
                        summary=self._summary, campaigns=tuple(campaigns)))
                    if not campaigns:
                        return self._summary
                    batch_started = prompt('review',
                        'Review registered campaigns. Start Batch is a separate user choice; official permission remains UNKNOWN.',
                        browser, allow_batch=True) == ManualAction.BATCH
                elif login or not campaigns:
                    browser.navigate(OFFICIAL_LIST_URL)
                    prompt("login" if login else "list",
                           "Use the official browser UI. Authentication remains UNKNOWN. Continue when ready, or report restrictions.", browser)
                if batch and not discover:
                    batch_started = prompt('review',
                        'Review registered campaigns. Explicitly Start Batch for this run; official permission remains UNKNOWN.',
                        browser, allow_batch=True) == ManualAction.BATCH
                if batch_started and not authenticated:
                    verify_login(browser)
                self._check_stop()
                if batch_started:
                    self.emit(RunnerEvent('batch', 'started', summary=self._summary))
                if service is None:
                    service = self.service_factory(browser)
                for campaign in campaigns:
                    self._check_stop()
                    current = campaign
                    self.emit(RunnerEvent("current", "Opening user supplied official campaign.", campaign))
                    # A stop raised by an event handler must prevent the next navigation.
                    self._check_stop()
                    if batch_started:
                        in_flight = True
                        result = service.run_automatic(campaign, should_stop=interrupted)
                        in_flight = False
                        opened += 1
                        results.append(result)
                        current = None
                        update()
                        self.emit(RunnerEvent('result', result.reason, campaign, self._summary))
                        if result.outcome not in (Outcome.CONFIRMED, Outcome.SKIPPED):
                            stopped = True
                            errored = result.outcome == Outcome.FAILED
                            break
                        continue
                    service.open_for_manual_participation(campaign)
                    opened += 1
                    prompt("campaign", "Participate directly in the official UI. Continue, stop, or report a restriction. Result remains UNKNOWN.", browser)
                    results.append(service.manual_result(campaign))
                    current = None
                    update()
                    self.emit(RunnerEvent("result", "Manual result UNKNOWN.", campaign, self._summary))
        except StopRequested:
            stopped = True
            if current is not None and in_flight:
                results.append(ParticipationResult(current.id, Outcome.UNKNOWN,
                    'Stopped while processing; participation could not be confirmed.'))
                current = None
        except AccessRestrictedError:
            stopped = True
            errored = True
            self.emit(RunnerEvent("error", "Access, CAPTCHA, or authentication restriction. Run stopped; no retry."))
            if current is not None:
                results.append(ParticipationResult(current.id, Outcome.UNKNOWN, "Run stopped at a restriction."))
                current = None
        except AppError as error:
            stopped = True
            errored = True
            self.emit(RunnerEvent("error", str(error)))
            if current is not None:
                results.append(ParticipationResult(current.id, Outcome.UNKNOWN if in_flight else Outcome.FAILED, "Page could not be processed; result is unverified."))
                current = None
        except Exception:
            stopped = True
            errored = True
            self.emit(RunnerEvent("error", "Run could not continue. Check configuration, browser installation, or dedicated profile availability."))
            if current is not None:
                results.append(ParticipationResult(current.id, Outcome.UNKNOWN if in_flight else Outcome.FAILED, "Page could not be processed; result is unverified."))
                current = None
        except BaseException:
            stopped = True
            raise
        finally:
            completed = {r.campaign_id for r in results}
            if stopped:
                for campaign in campaigns:
                    if campaign.id not in completed:
                        results.append(ParticipationResult(campaign.id, Outcome.CANCELLED, "Stopped before completion."))
            update()
            self._stop.clear()
            self._restriction.clear()
            self._running.release()
            self.emit(RunnerEvent("summary", "This run only; no donation amount or historical totals are recorded.", summary=self._summary))
        return self._summary
