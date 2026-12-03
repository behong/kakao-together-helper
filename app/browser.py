import os
from pathlib import Path
import shutil
import sys
import threading
from urllib.parse import urlsplit
from .campaigns import validate_navigation_url
from .config import Config
from .errors import AccessRestrictedError, BrowserError, ConfigurationError, ProfileBusyError


def data_directory() -> Path:
    value = os.environ.get("LOCALAPPDATA")
    if not value or not Path(value).is_absolute():
        raise ConfigurationError("LOCALAPPDATA must identify an absolute local data directory.")
    return Path(value) / "KakaoTogetherV2"


def _safe_root() -> Path:
    root = data_directory()
    for candidate in (root, *root.parents):
        if candidate.is_symlink() or candidate.is_junction():
            raise ConfigurationError("The application data directory cannot use filesystem links.")
    root.mkdir(parents=True, exist_ok=True)
    return root


class ProfileLock:
    """OS lock released on exit/crash; a leftover lock file is harmless."""

    def __init__(self) -> None:
        self._stream = None

    def acquire(self) -> Path:
        if self._stream is not None:
            raise ProfileBusyError("The dedicated browser profile is already in use.")
        root = _safe_root()
        lock_path = root / "profile.lock"
        if lock_path.is_symlink() or lock_path.is_junction():
            raise ConfigurationError("The profile lock cannot use filesystem links.")
        stream = lock_path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                stream.seek(0, 2)
                if stream.tell() == 0:
                    stream.write(b"0")
                    stream.flush()
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            stream.close()
            raise ProfileBusyError("The dedicated browser profile is in use. Close the other helper first.") from None
        self._stream = stream
        profile = root / "browser-profile"
        if profile.is_symlink() or profile.is_junction():
            self.release()
            raise ConfigurationError("The browser profile cannot use filesystem links.")
        return profile

    def release(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None


def reset_profile(*, confirmed: bool = False) -> None:
    if confirmed is not True:
        raise ConfigurationError("Profile reset requires explicit confirmation.")
    lock = ProfileLock()
    try:
        profile = lock.acquire()
        expected = data_directory().resolve() / "browser-profile"
        if profile.resolve() != expected or profile.parent.resolve() != expected.parent:
            raise ConfigurationError("Profile reset target could not be validated.")
        if profile.exists():
            if not profile.is_dir():
                raise ConfigurationError("Profile reset target is not a directory.")
            # Refuse any links/junctions rather than traversing a redirected subtree.
            for current, dirs, files in os.walk(profile, followlinks=False):
                for name in dirs + files:
                    target = Path(current) / name
                    if target.is_symlink() or target.is_junction():
                        raise ConfigurationError("Profile reset refused a filesystem link; inspect the profile manually.")
            shutil.rmtree(profile)
    except (ConfigurationError, ProfileBusyError):
        raise
    except OSError:
        raise BrowserError("The dedicated profile could not be reset. Close its browser and try again.") from None
    finally:
        lock.release()


class BrowserManager:
    def __init__(self, config: Config):
        self.config = config
        self._lock = ProfileLock()
        self._playwright = None
        self.context = None
        self.page = None
        self._thread = None
        self._restricted = False

    def _assert_thread(self) -> None:
        if self._thread != threading.get_ident():
            raise BrowserError("Browser operations must stay on their owning worker thread.")

    def open(self) -> "BrowserManager":
        if self._thread is not None:
            raise BrowserError("The browser is already open.")
        self._thread = threading.get_ident()
        try:
            profile = self._lock.acquire()
            bundled = Path(getattr(sys, "_MEIPASS", "")) / "browsers"
            local = Path(__file__).resolve().parent.parent / ".browsers"
            if getattr(sys, "_MEIPASS", None) and bundled.is_dir():
                os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(bundled))
            elif local.is_dir():
                os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(local))
            from playwright.sync_api import sync_playwright
            self._playwright = sync_playwright().start()
            self.context = self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(profile), headless=False,
                accept_downloads=False,
            )
            self.context.on("response", self._on_response)
            self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
            self.page.set_default_navigation_timeout(self.config.navigation_timeout_ms)
            return self
        except (ConfigurationError, ProfileBusyError):
            self.close()
            raise
        except Exception:
            self.close()
            raise BrowserError("Browser startup failed. Install Playwright Chromium and close other uses of the dedicated profile.") from None
        except BaseException:
            self.close()
            raise

    def _on_response(self, response) -> None:
        try:
            if response.status not in (401, 403, 429):
                return
            request = response.request
            main_document = (request.is_navigation_request()
                             and response.frame == response.frame.page.main_frame)
            official_resource = urlsplit(response.url).hostname == "together.kakao.com"
            if main_document or official_resource:
                self._restricted = True
        except Exception:
            # An uninspectable response must not be treated as an unrestricted page.
            self._restricted = True

    def check_guard(self) -> None:
        self._assert_thread()
        if self._restricted:
            raise AccessRestrictedError("Access restriction detected. Stop this run; no automatic retry is performed.")

    def navigate(self, url: str) -> None:
        self._assert_thread()
        self.check_guard()
        url = validate_navigation_url(url)
        try:
            self.page.goto(url, wait_until="domcontentloaded", timeout=self.config.navigation_timeout_ms)
            self.check_guard()
        except AccessRestrictedError:
            raise
        except Exception:
            self.check_guard()
            raise BrowserError("Navigation failed. Stop and inspect the official browser page manually.") from None

    def pump_events(self, milliseconds: int = 100) -> None:
        """Call on the browser owner thread while waiting for a human response."""
        self._assert_thread()
        self.check_guard()
        try:
            self.page.wait_for_timeout(min(max(milliseconds, 1), 250))
        except Exception:
            self.check_guard()
            raise BrowserError("The browser page is unavailable. Stop this run and reopen the helper.") from None
        self.check_guard()

    def close(self) -> None:
        if self._thread is None:
            return
        self._assert_thread()
        try:
            if self.context is not None:
                try:
                    self.context.close()
                except Exception:
                    pass
            if self._playwright is not None:
                try:
                    self._playwright.stop()
                except Exception:
                    pass
        finally:
            self.context = self.page = self._playwright = None
            self._lock.release()
            self._thread = None

    def __enter__(self) -> "BrowserManager":
        return self.open()

    def __exit__(self, *_args) -> None:
        self.close()
