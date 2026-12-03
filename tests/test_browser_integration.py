"""Opt-in real Chromium tests. All page responses are local fixtures, no server."""
import os
import json
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from tkinter import TclError

import pytest

from app.browser import BrowserManager, reset_profile
from app.config import Config
from app.errors import AccessRestrictedError
from app.models import ManualAction
from app.runner import Runner

pytestmark = pytest.mark.skipif(
    os.environ.get('RUN_BROWSER_TESTS') != '1',
    reason='Set RUN_BROWSER_TESTS=1 after installing Chromium.',
)
URL = 'https://together.kakao.com/fundraisings/1'
OTHER = 'https://together.kakao.com/fundraisings/2'
HTML = (Path(__file__).parent / 'fixtures/manual-campaign.html').read_text(encoding='utf-8')


def isolated_gui_test(name):
    # Tcl/Tk initialization and teardown must not leak between browser workers
    # and later Tk roots in this pytest process. Test the whole GUI in its own
    # process instead of skipping an initialization failure.
    code = ("import runpy, pytest, datetime, types\n"
            f"namespace = runpy.run_path({str(Path(__file__).resolve())!r})\n"
            "patcher = pytest.MonkeyPatch()\n"
            "patcher.setattr('app.history.date', types.SimpleNamespace(today=lambda: datetime.date(2026, 12, 3)))\n"
            f"namespace[{name!r}](patcher)\n"
            "patcher.undo()\n")
    env = dict(os.environ, GUI_BROWSER_CHILD='1')
    result = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, timeout=45)
    assert result.returncode == 0, result.stderr.decode('utf-8', errors='replace')


class FixtureBrowser(BrowserManager):
    def open(self):
        super().open()
        self.context.route('**/*', lambda route: route.fulfill(
            status=200, content_type='text/html; charset=utf-8', body=HTML))
        return self


@pytest.fixture(autouse=True)
def isolated_profile(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))


def test_real_browser_runner_sequence_and_cleanup():
    pages = []
    contexts = []
    def interact(event, browser):
        assert browser.page.title() == 'Local manual campaign fixture'
        pages.append(browser.page.url)
        contexts.append(browser.context)
        return ManualAction.NEXT
    summary = Runner(Config(), browser_factory=FixtureBrowser).run([URL, OTHER], interact=interact)
    assert not summary.error
    assert pages == [URL, OTHER]
    assert summary.opened == summary.unknown == 2 and summary.confirmed == 0
    assert not contexts[0].pages
    reset_profile(confirmed=True)  # Confirms Chromium and profile lock released.


@pytest.mark.parametrize('status', [401, 403, 429])
def test_real_browser_http_guard(status):
    with FixtureBrowser(Config()) as browser:
        browser.context.unroute('**/*')
        browser.context.route('**/*', lambda route: route.fulfill(
            status=status, content_type='text/html', body='Local restriction fixture'))
        with pytest.raises(AccessRestrictedError):
            browser.navigate(URL)


def test_real_profile_reuses_noncredential_test_marker():
    # This is a test-only localStorage marker, never an account/session token.
    with FixtureBrowser(Config()) as browser:
        browser.navigate(URL)
        browser.page.evaluate("localStorage.setItem('fixture-marker', 'persisted')")
    with FixtureBrowser(Config()) as browser:
        browser.navigate(URL)
        assert browser.page.evaluate("localStorage.getItem('fixture-marker')") == 'persisted'
    reset_profile(confirmed=True)


def test_real_browser_gui_close_during_manual_prompt(monkeypatch):
    if os.environ.get('GUI_BROWSER_CHILD') != '1':
        return isolated_gui_test('test_real_browser_gui_close_during_manual_prompt')
    from app import ui
    contexts = []
    class CapturedBrowser(FixtureBrowser):
        def open(self):
            super().open()
            contexts.append(self.context)
            return self
    monkeypatch.setattr(ui, 'Runner', lambda config, emit: Runner(
        config, emit=emit, browser_factory=CapturedBrowser))
    app = ui.TogetherApp()
    app.withdraw()
    app.links.insert('1.0', URL + '\n' + OTHER)
    app._start()
    try:
        deadline = monotonic() + 20
        while app._active_prompt is None and monotonic() < deadline:
            app.update()
            sleep(0.02)
        assert app._active_prompt is not None
    finally:
        app._close()
        deadline = monotonic() + 20
        while app._worker.is_alive() and monotonic() < deadline:
            app.update()
            sleep(0.02)
        assert not app._worker.is_alive()
        try:
            app.update()
            if app.winfo_exists():
                app.destroy()
        except TclError:
            pass
    assert contexts and not contexts[0].pages
    assert app._runner.get_summary().opened == 1


def test_real_gui_login_detection_registers_list_without_participation(monkeypatch):
    if os.environ.get('GUI_BROWSER_CHILD') != '1':
        return isolated_gui_test('test_real_gui_login_detection_registers_list_without_participation')
    from app import ui
    clicks = []
    requests = []
    history_html = (Path(__file__).parent/'fixtures/history.html').read_text(encoding='utf-8').replace('HISTORY_ROWS', json.dumps({
        '2026': [{'id':'2', 'kind':'응원 참여'}, {'id':'3', 'kind':'댓글 참여'}],
        '2025': [{'id':'4', 'kind':'응원 참여'}],
    }))
    class LoginListBrowser(BrowserManager):
        def open(self):
            super().open()
            self.page.on('console', lambda message: clicks.append(message.text))
            def serve(route):
                requests.append(route.request.url)
                if route.request.url.endswith('/my'):
                    body = '<h1>마이페이지</h1><button>로그아웃</button>'
                elif route.request.url.endswith('/fundraisings/now'):
                    body = ''.join(f'<a href="/fundraisings/{i}">{i}</a>' for i in range(1, 5))
                elif route.request.url.endswith('/my/donations'):
                    body = history_html
                else:
                    raise AssertionError('Registration must not open individual campaigns')
                route.fulfill(status=200, content_type='text/html; charset=utf-8', body=body)
            self.context.route('**/*', serve)
            return self
    monkeypatch.setattr(ui, 'Runner', lambda config, emit: Runner(config, emit=emit, browser_factory=LoginListBrowser))
    app = ui.TogetherApp()
    app.withdraw()
    app._start(login=True)
    try:
        deadline = monotonic() + 20
        while app._active_prompt is None and monotonic() < deadline:
            app.update()
            sleep(0.02)
        assert app._active_prompt is not None
        assert '로그인 확인 완료' in app.auth_label.cget('text')
        assert '등록 2개' in app.list_label.cget('text')
        assert app.links.get('1.0', 'end').strip().splitlines() == [URL, 'https://together.kakao.com/fundraisings/3']
        assert '응원 내역 2개 제외' in app.detail_label.cget('text')
        assert app.start_button.cget('state') == 'normal'
        assert not clicks
        assert not any('/fundraisings/' in url and not url.endswith('/now') for url in requests)
        assert app._runner.get_summary().opened == 0
    finally:
        app._close()
        deadline = monotonic() + 20
        while app._worker.is_alive() and monotonic() < deadline:
            app.update()
            sleep(0.02)
        assert not app._worker.is_alive()
        try:
            app.update()
            if app.winfo_exists():
                app.destroy()
        except TclError:
            pass


def test_real_gui_batch_button_processes_all_without_next_prompts(monkeypatch):
    if os.environ.get('GUI_BROWSER_CHILD') != '1':
        return isolated_gui_test('test_real_gui_batch_button_processes_all_without_next_prompts')
    from app import ui
    html=(Path(__file__).parent/'fixtures/cheer.html').read_text(encoding='utf-8').replace('SCENARIO','ready')
    history_html=(Path(__file__).parent/'fixtures/history.html').read_text(encoding='utf-8').replace('HISTORY_ROWS', '{}')
    clicks=[]
    class BatchBrowser(BrowserManager):
        def open(self):
            super().open()
            self.page.on('console',lambda message:clicks.append(message.text))
            def serve(route):
                url=route.request.url
                if url.endswith('/my'):
                    body='<h1>마이페이지</h1><button>로그아웃</button>'
                elif url.endswith('/fundraisings/now'):
                    body='<a href="/fundraisings/1/story">One</a><a href="/fundraisings/2/story">Two</a>'
                elif url.endswith('/my/donations'):
                    body=history_html
                else:
                    body=html
                route.fulfill(status=200,content_type='text/html; charset=utf-8',body=body)
            self.context.route('**/*',serve)
            return self
    monkeypatch.setattr(ui,'Runner',lambda config,emit:Runner(config,emit=emit,browser_factory=BatchBrowser))
    app=ui.TogetherApp()
    app.withdraw()
    assert app.start_button.cget('state') == 'disabled'
    assert app.login_button.cget('text').startswith('1.')
    assert app.start_button.cget('text').startswith('2.')
    assert not any(hasattr(app, name) for name in ('next_button', 'stop_button', 'restricted_button'))
    app.login_button.invoke()
    def until(predicate):
        deadline=monotonic()+25
        while monotonic()<deadline:
            app.update()
            if predicate(): return
            sleep(.02)
        raise AssertionError('Batch GUI did not reach expected state')
    try:
        until(lambda:app._active_prompt is not None)
        assert app.start_button.cget('state')=='normal'
        assert app.start_button.cget('text').startswith('2.')
        assert '일괄 응원' in app.start_button.cget('text')
        app.start_button.invoke()
        until(lambda:not app._worker.is_alive() and not app._run_busy)
        result=app._runner.get_summary()
        assert result.confirmed==2 and result.unknown==0 and not result.error
        assert clicks.count('fixture-heart')==2
        assert app.state_label.cget('text')=='일괄 응원 완료'
    finally:
        app._close()
        try:
            app.update()
            if app.winfo_exists(): app.destroy()
        except TclError:
            pass
