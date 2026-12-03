import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

from app.auth import AuthService
from app.browser import BrowserManager, ProfileLock, reset_profile
from app.campaigns import CampaignService, normalize_campaign_url, read_links_file, OFFICIAL_LIST_URL
from app.cli import main
from app.config import Config, load_config
from app.errors import AccessRestrictedError, BrowserError, ConfigurationError, ProfileBusyError
from app.models import AuthStatus, ManualAction, Outcome
from app.policy import PolicyGate
from app.runner import Runner

URL = "https://together.kakao.com/fundraisings/142017"
OTHER = "https://together.kakao.com/fundraisings/142018"


@pytest.mark.parametrize("url", [
    "http://together.kakao.com/fundraisings/1", "https://together.kakao.com.evil.test/fundraisings/1",
    "https://user@together.kakao.com/fundraisings/1", "https://together.kakao.com:443/fundraisings/1",
    URL + "?secret=example", URL + "#section", URL + "?", URL + "#",
    "https://TOGETHER.kakao.com/fundraisings/1", "https://together.kakao.com/fundraisings/%31",
    "https://together.kakao.com/fundraisings/../1", "https://together.kakao.com/fundraisings/1/other",
    "https://together.kakao.com/fundraisings/１", "https://together.kakao.com/fundraisings/1\nsecret",
    "https://together.kakao.com\\@evil.test/fundraisings/1", "file:///fundraisings/1",
])
def test_reject_unsafe_urls(url):
    with pytest.raises(ConfigurationError):
        normalize_campaign_url(url)


def test_normalize_dedupe_and_bound():
    assert normalize_campaign_url(" " + URL + "/story/ ") == URL
    campaigns = CampaignService.from_urls([URL, URL + "/", URL + "/story", OTHER])
    assert [campaign.url for campaign in campaigns] == [URL, OTHER]
    assert campaigns[0].status.value == "unknown"
    with pytest.raises(ConfigurationError):
        CampaignService.from_urls([URL, OTHER], limit=1)


def test_discovery_is_explicitly_unavailable():
    with pytest.raises(ConfigurationError, match="unavailable"):
        CampaignService.discover()


@pytest.mark.parametrize("overrides", [
    {"mode": "auto"}, {"mode": []}, {"headless": True}, {"headless": 0},
    {"navigation_timeout_ms": True}, {"navigation_timeout_ms": 0},
    {"navigation_timeout_ms": 120001}, {"max_campaigns": 101},
    {"max_discovery_pages": 0}, {"save_diagnostic_logs": True},
])
def test_strict_config(overrides):
    with pytest.raises(ConfigurationError):
        Config(**overrides)


def test_edited_policy_cannot_enable_auto(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"mode": "manual", "policy": "approved"}), encoding="utf-8")
    with pytest.raises(ConfigurationError):
        load_config(config)
    assert PolicyGate.check().official_permission_confirmed is False
    assert AuthService.manual_login_acknowledged() is AuthStatus.UNKNOWN


def test_config_and_file_errors_hide_private_contents(tmp_path):
    config = tmp_path / "private-token-config.json"
    config.write_text("private-secret", encoding="utf-8")
    with pytest.raises(ConfigurationError) as error:
        load_config(config)
    assert "private" not in str(error.value)
    links = tmp_path / "links.txt"
    links.write_text("# Comment\n" + URL + "\n\n", encoding="utf-8-sig")
    assert read_links_file(links) == [URL]


class FakeBrowser:
    def __init__(self, config):
        self.urls = []
        self.closed = False
        self.restricted = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.closed = True

    def navigate(self, url):
        self.check_guard()
        self.urls.append(url)

    def check_guard(self):
        if self.restricted:
            raise AccessRestrictedError("Access restriction detected.")


def make_runner(emit=None):
    browser = FakeBrowser(Config())
    runner = Runner(Config(), browser_factory=lambda _: browser, emit=emit)
    return runner, browser


def test_manual_acknowledgement_never_confirms_success_and_closes():
    runner, browser = make_runner()
    summary = runner.run([URL, URL + "/story", OTHER], interact=lambda *_: ManualAction.NEXT)
    assert browser.urls == [URL, OTHER]
    assert browser.closed
    assert summary.total == summary.opened == summary.unknown == 2
    assert summary.confirmed == summary.failed == 0
    assert all(result.outcome == Outcome.UNKNOWN for result in summary.results)


def test_stop_prevents_next_navigation():
    runner, browser = make_runner()
    summary = runner.run([URL, OTHER], interact=lambda *_: ManualAction.STOP)
    assert browser.urls == [URL]
    assert summary.stopped and summary.cancelled == 2
    assert summary.confirmed == 0


def test_stop_from_current_event_prevents_first_navigation():
    def on_event(event):
        if event.kind == "current":
            runner.request_stop()
    runner, browser = make_runner(emit=on_event)
    summary = runner.run([URL], interact=lambda *_: ManualAction.NEXT)
    assert not browser.urls
    assert summary.cancelled == 1


def test_stop_before_start_does_not_open_browser():
    factory = Mock(side_effect=AssertionError("Browser must not open"))
    runner = Runner(Config(), browser_factory=factory)
    runner.request_stop()
    result = runner.run([URL], interact=lambda *_: ManualAction.NEXT)
    factory.assert_not_called()
    assert result.cancelled == 1


def test_stop_from_state_event_prevents_browser_startup():
    factory = Mock(side_effect=AssertionError("Browser must not open"))
    def on_event(event):
        if event.kind == "state":
            runner.request_stop()
    runner = Runner(Config(), browser_factory=factory, emit=on_event)
    result = runner.run([URL], interact=lambda *_: ManualAction.NEXT)
    factory.assert_not_called()
    assert result.cancelled == 1 and not result.error


def test_restriction_no_retry_and_cleanup():
    runner, browser = make_runner()
    def interact(_event, active):
        active.restricted = True
        return ManualAction.NEXT
    summary = runner.run([URL, OTHER], interact=interact)
    assert browser.urls == [URL]
    assert browser.closed and summary.stopped
    assert summary.unknown == summary.cancelled == 1


def test_report_captcha_stops_without_selector_guess():
    runner, browser = make_runner()
    summary = runner.run([URL, OTHER], interact=lambda *_: ManualAction.RESTRICTED)
    assert browser.closed and browser.urls == [URL]
    assert summary.stopped and summary.confirmed == 0


def test_empty_login_run_opens_only_official_list():
    runner, browser = make_runner()
    prompts = []
    def interact(event, _browser):
        prompts.append(event.kind)
        return ManualAction.NEXT
    summary = runner.run([], interact=interact, login=True)
    assert browser.urls == [OFFICIAL_LIST_URL]
    assert prompts == ["login"] and summary.total == 0


def test_summary_is_current_run_only():
    runner, _ = make_runner()
    runner.run([URL, OTHER], interact=lambda *_: ManualAction.NEXT)
    result = runner.run([URL], interact=lambda *_: ManualAction.NEXT)
    assert result.total == result.unknown == 1


def test_browser_failure_message_sanitized_and_next_target_cancelled():
    events = []
    runner, browser = make_runner(emit=events.append)
    browser.navigate = Mock(side_effect=RuntimeError("cookie=private-secret"))
    summary = runner.run([URL, OTHER], interact=lambda *_: ManualAction.NEXT)
    assert summary.failed == summary.cancelled == 1 and browser.closed
    assert "private-secret" not in repr(events)


def test_startup_failure_is_error_even_if_all_targets_cancelled():
    runner = Runner(Config(), browser_factory=Mock(side_effect=BrowserError("Browser startup failed.")))
    summary = runner.run([URL, OTHER], interact=lambda *_: ManualAction.NEXT)
    assert summary.error and summary.stopped and summary.cancelled == 2


def test_profile_collision_gives_actionable_fixed_message():
    events = []
    runner = Runner(Config(), browser_factory=Mock(side_effect=ProfileBusyError("The dedicated browser profile is in use.")), emit=events.append)
    summary = runner.run([URL], interact=lambda *_: ManualAction.NEXT)
    assert summary.error
    assert any("profile is in use" in event.message for event in events)


@pytest.mark.parametrize("status", [401, 403, 429])
def test_http_guard_main_document_and_official_resource(status):
    browser = BrowserManager(Config())
    page = SimpleNamespace()
    frame = SimpleNamespace(page=page)
    page.main_frame = frame
    response = SimpleNamespace(status=status, request=SimpleNamespace(is_navigation_request=lambda: True),
                               frame=frame, url="https://accounts.kakao.com/")
    browser._on_response(response)
    assert browser._restricted
    browser._restricted = False
    response.request.is_navigation_request = lambda: False
    response.url = "https://together.kakao.com/some-resource"
    browser._on_response(response)
    assert browser._restricted


def test_third_party_subresource_is_not_false_restriction():
    browser = BrowserManager(Config())
    response = SimpleNamespace(status=403, request=SimpleNamespace(is_navigation_request=lambda: False),
                               url="https://example.test/ad")
    browser._on_response(response)
    assert not browser._restricted


def test_successful_uninspectable_response_does_not_block():
    browser = BrowserManager(Config())
    browser._on_response(SimpleNamespace(status=200))
    assert not browser._restricted


def test_profile_exclusive_lock_and_reset_confirmation(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    first, second = ProfileLock(), ProfileLock()
    profile = first.acquire()
    try:
        with pytest.raises(ProfileBusyError):
            second.acquire()
        with pytest.raises(ProfileBusyError):
            reset_profile(confirmed=True)
    finally:
        first.release()
    profile.mkdir()
    (profile / "session").write_text("sensitive", encoding="utf-8")
    outside = tmp_path / "unrelated.txt"
    outside.write_text("keep", encoding="utf-8")
    with pytest.raises(ConfigurationError):
        reset_profile()
    assert profile.exists()
    reset_profile(confirmed=True)
    assert not profile.exists() and outside.read_text(encoding="utf-8") == "keep"
    # Stale lock files are not stale OS locks and need no unsafe deletion.
    second.acquire()
    second.release()


def test_browser_thread_ownership():
    browser = BrowserManager(Config())
    with pytest.raises(BrowserError, match="owning"):
        browser.check_guard()


def test_check_cli_never_opens_browser(capsys, monkeypatch):
    monkeypatch.setattr(BrowserManager, "open", Mock(side_effect=AssertionError("Must not open")))
    assert main(["--check", "--url", URL, "--url", URL + "/story"]) == 0
    output = capsys.readouterr().out
    assert "Unique campaigns: 1" in output and "Authentication: UNKNOWN" in output


def test_cli_auto_rejected_without_browser(capsys):
    assert main(["--mode", "auto", "--check"]) == 2
    assert "unavailable" in capsys.readouterr().err


def test_reset_cli_requires_exact_confirmation(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    reset = Mock(side_effect=AssertionError("Must not reset"))
    monkeypatch.setattr("app.cli.reset_profile", reset)
    assert main(["--reset-profile"]) == 0
    reset.assert_not_called()
    assert "cancelled" in capsys.readouterr().out
