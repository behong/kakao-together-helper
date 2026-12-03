"""GUI lifecycle tests use a real Tk window and a fake browser, never the site."""
from threading import Event, get_ident
from time import monotonic, sleep
from tkinter import TclError
from unittest.mock import Mock
from functools import wraps
from pathlib import Path
import os
import subprocess
import sys

import pytest

from app import ui
from app.models import ManualAction
from app.runner import Runner

URL = 'https://together.kakao.com/fundraisings/142017'
OTHER = 'https://together.kakao.com/fundraisings/142018'


class FakeBrowser:
    def __init__(self, _config):
        self.urls = []
        self.threads = []
        self.closed = False

    def __enter__(self):
        self.threads.append(get_ident())
        return self

    def __exit__(self, *_args):
        self.threads.append(get_ident())
        self.closed = True

    def navigate(self, url):
        self.threads.append(get_ident())
        self.urls.append(url)

    def pump_events(self, _milliseconds):
        self.threads.append(get_ident())
        Event().wait(0.005)

    def check_guard(self):
        self.threads.append(get_ident())


@pytest.fixture
def window():
    if os.environ.get('GUI_UI_CHILD') != '1':
        yield None
        return
    try:
        app = ui.TogetherApp()
    except TclError:
        pytest.skip('A Tk display is required for GUI tests.')
    app.withdraw()
    yield app
    if exists(app):
        app._close()
        until(app, lambda: not exists(app))


def exists(app):
    try:
        return bool(app.winfo_exists())
    except TclError:
        return False


def until(app, predicate, timeout=3):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        app.update()
        if predicate():
            return
        sleep(0.005)
    raise AssertionError('GUI did not reach the expected state.')


def wire_browser(monkeypatch):
    browsers = []
    def factory(config):
        browser = FakeBrowser(config)
        browsers.append(browser)
        return browser
    monkeypatch.setattr(ui, 'Runner', lambda config, emit: Runner(config, emit=emit, browser_factory=factory))
    return browsers


def isolated_ui(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if os.environ.get('GUI_UI_CHILD') == '1':
            return function(*args, **kwargs)
        result = subprocess.run([sys.executable, '-m', 'pytest',
            f'{Path(__file__).resolve()}::{function.__name__}', '-q', '-p', 'no:cacheprovider'],
            env=dict(os.environ, GUI_UI_CHILD='1'), capture_output=True, timeout=30)
        assert result.returncode == 0, (result.stdout + result.stderr).decode('utf-8', errors='replace')
        if b'1 skipped' in result.stdout:
            pytest.skip('A Tk display is required in the isolated GUI process.')
    return wrapper


@isolated_ui
def test_gui_sequential_flow_and_browser_thread_ownership(window, monkeypatch):
    browsers = wire_browser(monkeypatch)
    window.links.insert('1.0', URL + '\n' + OTHER)
    window._start()
    first_worker = window._worker
    window._start()  # A second start cannot make another worker/context.
    assert window._worker is first_worker
    until(window, lambda: window._active_prompt is not None)
    assert window.start_button.cget('state') == 'disabled'
    window._reply(ManualAction.NEXT)
    window._reply(ManualAction.NEXT)  # Duplicate click cannot skip a prompt.
    until(window, lambda: window._active_prompt is not None)
    assert browsers[0].urls == [URL, OTHER]
    assert window._runner.get_summary().unknown == 1
    window._reply(ManualAction.NEXT)
    until(window, lambda: not window._worker.is_alive() and window.start_button.cget('state') == 'normal')
    summary = window._runner.get_summary()
    assert summary.unknown == 2 and summary.confirmed == 0
    assert browsers[0].closed
    assert len(set(browsers[0].threads)) == 1
    assert browsers[0].threads[0] != get_ident()


@isolated_ui
def test_gui_close_while_waiting_cleans_browser_without_opening_next(window, monkeypatch):
    browsers = wire_browser(monkeypatch)
    window.links.insert('1.0', URL + '\n' + OTHER)
    window._start()
    until(window, lambda: window._active_prompt is not None)
    window._close()
    until(window, lambda: not exists(window))
    assert browsers[0].closed
    assert browsers[0].urls == [URL]
    assert not window._worker.is_alive()


@isolated_ui
def test_gui_report_restriction_stops(window, monkeypatch):
    browsers = wire_browser(monkeypatch)
    window.links.insert('1.0', URL + '\n' + OTHER)
    window._start()
    until(window, lambda: window._active_prompt is not None)
    window._reply(ManualAction.RESTRICTED)
    until(window, lambda: not window._worker.is_alive() and window.start_button.cget('state') == 'normal')
    assert browsers[0].closed and browsers[0].urls == [URL]
    assert window._runner.get_summary().error
    assert window.state_label.cget('text') == '작업 중단'


@isolated_ui
def test_gui_profile_reset_cannot_run_without_confirmation(window, monkeypatch):
    monkeypatch.setattr(ui.messagebox, 'askyesno', lambda *_args, **_kwargs: False)
    reset = Mock()
    monkeypatch.setattr(ui, 'reset_profile', reset)
    window._reset()
    reset.assert_not_called()
