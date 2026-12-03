"""Keep test scratch data inside the workspace, including restricted Windows runs.

The standard pytest tmp_path fixture uses mode 0700, which creates unreadable
directories in the managed Windows sandbox. Ordinary inherited permissions work.
"""
from pathlib import Path
import shutil
import uuid
from datetime import date
from types import SimpleNamespace
import pytest


@pytest.fixture(autouse=True)
def fixed_history_calendar(monkeypatch):
    # Fixture years are fixed; the production app uses the local current date.
    monkeypatch.setattr('app.history.date', SimpleNamespace(today=lambda: date(2026, 12, 3)))


@pytest.fixture
def tmp_path():
    root = Path(__file__).resolve().parents[1] / ".test-data"
    root.mkdir(exist_ok=True)
    path = root / uuid.uuid4().hex
    path.mkdir()
    try:
        yield path
    finally:
        if path.resolve().parent == root.resolve():
            shutil.rmtree(path)
