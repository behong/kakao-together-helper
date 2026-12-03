from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.auth import AuthService
from app.campaigns import CampaignService, DiscoveryResult, OFFICIAL_MY_URL
from app.config import Config
from app.errors import AccessRestrictedError, StopRequested
from app.models import AuthStatus, Campaign, CampaignStatus, ManualAction, Outcome, ParticipationResult
from app.runner import Runner
from app.history import HistoryService, HistoryResult
from app.cli import batch_console_interaction
from app.models import RunnerEvent

URL = 'https://together.kakao.com/fundraisings/1'
OTHER = 'https://together.kakao.com/fundraisings/2'


class Browser:
    def __init__(self, _config):
        self.closed = False
        self.urls = []
    def navigate(self, url):
        self.urls.append(url)
    def check_guard(self):
        pass
    def __enter__(self):
        return self
    def __exit__(self, *_):
        self.closed = True


def setup(monkeypatch, outcomes=(Outcome.CONFIRMED, Outcome.SKIPPED)):
    monkeypatch.setattr(AuthService, 'wait_for_manual_login', lambda *_a, **_k: AuthStatus.LOGGED_IN)
    monkeypatch.setattr(HistoryService, 'read', Mock(return_value=HistoryResult(frozenset(), (2026,))))
    browser = Browser(Config())
    values = iter(outcomes)
    calls = []
    def automatic(campaign, should_stop):
        should_stop()
        calls.append(campaign.id)
        return ParticipationResult(campaign.id, next(values), 'Fixture outcome')
    service = SimpleNamespace(run_automatic=Mock(side_effect=automatic),
        inspect_campaign=Mock(return_value=(CampaignStatus.ELIGIBLE, 'Eligible fixture')),
        open_for_manual_participation=Mock(),
        manual_result=lambda c: ParticipationResult(c.id, Outcome.UNKNOWN))
    events = []
    runner = Runner(Config(), browser_factory=lambda _: browser,
                    service_factory=lambda _: service, emit=events.append)
    return runner, browser, service, calls, events


def test_batch_button_choice_runs_all_without_per_campaign_prompts(monkeypatch):
    runner, browser, service, calls, events = setup(monkeypatch)
    prompts = []
    def interact(event, _):
        prompts.append(event.kind)
        assert len(event.campaigns) == 2
        return ManualAction.BATCH
    result = runner.run([URL, OTHER], batch=True, interact=interact)
    assert prompts == ['review']
    assert calls == ['1', '2']
    assert result.confirmed == result.skipped == 1 and result.opened == 2
    assert not result.stopped and not result.error and browser.closed
    assert browser.urls == [OFFICIAL_MY_URL]
    assert any(event.kind == 'batch' for event in events)
    service.open_for_manual_participation.assert_not_called()


def test_batch_setting_alone_does_not_authorize_actions(monkeypatch):
    runner, browser, service, calls, _ = setup(monkeypatch)
    result = runner.run([URL, OTHER], batch=True, interact=lambda *_: ManualAction.STOP)
    assert not calls and browser.closed and result.cancelled == 2
    service.run_automatic.assert_not_called()


def test_regular_next_remains_manual(monkeypatch):
    runner, _, service, calls, _ = setup(monkeypatch)
    result = runner.run([URL], batch=True, interact=lambda *_: ManualAction.NEXT)
    assert not calls and result.unknown == 1
    service.open_for_manual_participation.assert_called_once()


def test_auth_failure_prevents_executor_construction(monkeypatch):
    monkeypatch.setattr(AuthService, 'wait_for_manual_login', lambda *_a, **_k: AuthStatus.UNKNOWN)
    browser = Browser(Config())
    factory = Mock(side_effect=AssertionError('Do not create executor'))
    runner = Runner(Config(), browser_factory=lambda _: browser, service_factory=factory)
    result = runner.run([URL], batch=True, interact=lambda *_: ManualAction.BATCH)
    assert result.error and browser.closed
    factory.assert_not_called()


@pytest.mark.parametrize('outcome', [Outcome.UNKNOWN, Outcome.FAILED])
def test_ambiguous_or_failed_action_stops_remaining_without_retry(monkeypatch, outcome):
    runner, browser, service, calls, _ = setup(monkeypatch, [outcome])
    result = runner.run([URL, OTHER], batch=True, interact=lambda *_: ManualAction.BATCH)
    assert calls == ['1'] and result.stopped and result.cancelled == 1 and browser.closed
    assert result.unknown == (outcome == Outcome.UNKNOWN)
    service.run_automatic.assert_called_once()


def test_stop_during_batch_does_not_open_next_campaign(monkeypatch):
    runner, _, service, calls, _ = setup(monkeypatch)
    def stop(campaign, should_stop):
        runner.request_stop()
        should_stop()
    service.run_automatic.side_effect = stop
    result = runner.run([URL, OTHER], batch=True, interact=lambda *_: ManualAction.BATCH)
    assert result.stopped and result.unknown == 1 and result.cancelled == 1
    assert service.run_automatic.call_count == 1


def test_http_restriction_stops_batch_and_closes(monkeypatch):
    runner, browser, service, calls, _ = setup(monkeypatch)
    service.run_automatic.side_effect = AccessRestrictedError('Fixture restriction')
    result = runner.run([URL, OTHER], batch=True, interact=lambda *_: ManualAction.BATCH)
    assert result.error and result.unknown == 1 and result.cancelled == 1 and browser.closed
    assert service.run_automatic.call_count == 1


def test_discovered_list_allows_separate_batch_choice(monkeypatch):
    runner, _, _, calls, _ = setup(monkeypatch)
    monkeypatch.setattr(CampaignService, 'discover', lambda *_a, **_k: DiscoveryResult((Campaign('1', URL), Campaign('2', OTHER)), True, 1))
    result = runner.run([], discover=True, interact=lambda *_: ManualAction.BATCH)
    assert calls == ['1', '2'] and result.confirmed == 1


def test_registration_filters_before_review_and_does_not_click(monkeypatch):
    runner, _, service, calls, events = setup(monkeypatch, [Outcome.CONFIRMED])
    candidates = tuple(Campaign(str(i), f'https://together.kakao.com/fundraisings/{i}') for i in range(1, 5))
    monkeypatch.setattr(CampaignService, 'discover', lambda *_a, **_k: DiscoveryResult(candidates, True, 1))
    HistoryService.read.return_value = HistoryResult(frozenset({'1', '2', '3'}), (2026, 2025))
    def review(event, _browser):
        assert event.kind == 'review'
        assert [c.id for c in event.campaigns] == ['4']
        assert event.campaigns[0].status == CampaignStatus.UNKNOWN
        HistoryService.read.assert_called_once()
        service.inspect_campaign.assert_not_called()
        assert not calls
        return ManualAction.BATCH
    result = runner.run([], discover=True, interact=review)
    assert result.total == 1 and result.confirmed == 1 and result.cancelled == 0
    assert calls == ['4']
    assert [c.id for e in events if e.kind == 'discovered' for c in e.campaigns] == ['4']


def test_no_eligible_campaigns_does_not_prompt_or_start_batch(monkeypatch):
    runner, browser, service, calls, events = setup(monkeypatch)
    monkeypatch.setattr(CampaignService, 'discover', lambda *_a, **_k: DiscoveryResult((Campaign('1', URL),), True, 1))
    HistoryService.read.return_value = HistoryResult(frozenset({'1'}), (2026,))
    review = Mock(side_effect=AssertionError('No batch choice for an empty list'))
    result = runner.run([], discover=True, interact=review)
    assert result.total == 0 and not result.stopped and not calls and browser.closed
    assert not next(e for e in events if e.kind == 'discovered').campaigns


@pytest.mark.parametrize('restriction', [False, True])
def test_stop_or_restriction_during_filtering_never_registers_partial_list(monkeypatch, restriction):
    runner, browser, service, calls, events = setup(monkeypatch)
    monkeypatch.setattr(CampaignService, 'discover', lambda *_a, **_k: DiscoveryResult((Campaign('1', URL), Campaign('2', OTHER)), True, 1))
    if restriction:
        HistoryService.read.side_effect = AccessRestrictedError('Fixture restriction')
    else:
        def stop(*_args, **_kwargs):
            runner.request_stop()
            return HistoryResult(frozenset(), (2026,))
        HistoryService.read.side_effect = stop
    result = runner.run([], discover=True, interact=Mock(side_effect=AssertionError('No review')))
    assert result.stopped and browser.closed and not calls
    assert not any(e.kind == 'discovered' for e in events)
    HistoryService.read.assert_called_once()
    service.inspect_campaign.assert_not_called()


@pytest.mark.parametrize('answer,expected', [('',ManualAction.STOP),('batch',ManualAction.STOP),('BATCH',ManualAction.BATCH)])
def test_cli_requires_explicit_batch_token(monkeypatch, answer, expected):
    monkeypatch.setattr('app.cli._read_input',lambda *_args:answer)
    event=RunnerEvent('review','Review',campaigns=(Campaign('1',URL),))
    assert batch_console_interaction(event,None)==expected
