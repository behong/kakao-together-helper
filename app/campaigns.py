import re
from dataclasses import dataclass
from time import monotonic
from pathlib import Path
from itertools import count
from urllib.parse import urlsplit
from .errors import ConfigurationError, StopRequested
from .models import Campaign

OFFICIAL_HOST = "together.kakao.com"
OFFICIAL_LIST_URL = "https://together.kakao.com/fundraisings/now"
OFFICIAL_HOME_URL = "https://together.kakao.com/"
OFFICIAL_MY_URL = "https://together.kakao.com/my"
OFFICIAL_DONATIONS_URL = "https://together.kakao.com/my/donations"
_DETAIL = re.compile(r"/fundraisings/([0-9]{1,20})(?:/story)?/?\Z", re.ASCII)


def normalize_campaign_url(value: str) -> str:
    """Validate user input; route shape is not a claim of live availability."""
    if not isinstance(value, str):
        raise ConfigurationError("Enter an official HTTPS campaign URL.")
    value = value.strip()
    try:
        parsed = urlsplit(value)
        if (any(c.isspace() or ord(c) < 32 for c in value)
                or parsed.scheme != "https" or parsed.netloc != OFFICIAL_HOST
                or parsed.query or parsed.fragment or "?" in value or "#" in value):
            raise ValueError
        match = _DETAIL.fullmatch(parsed.path)
        if match is None:
            raise ValueError
        return f"https://{OFFICIAL_HOST}/fundraisings/{match.group(1)}"
    except ValueError:
        raise ConfigurationError("Only official HTTPS numeric campaign URLs are accepted; remove query and fragment.") from None


def validate_navigation_url(url: str) -> str:
    if url in (OFFICIAL_HOME_URL, OFFICIAL_LIST_URL, OFFICIAL_MY_URL, OFFICIAL_DONATIONS_URL):
        return url
    return normalize_campaign_url(url)


def read_links_file(path: str | Path) -> list[str]:
    try:
        # Bound local input without printing paths or contents on failure.
        with Path(path).open("r", encoding="utf-8-sig") as stream:
            content = stream.read(256001)
        if len(content) > 256000:
            raise ConfigurationError("Links file is too large.")
        return [line.strip() for line in content.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    except (OSError, UnicodeError):
        raise ConfigurationError("Links file could not be read as UTF-8 text.") from None


@dataclass(frozen=True)
class DiscoveryResult:
    campaigns: tuple[Campaign, ...]
    truncated: bool
    rounds: int


class CampaignService:
    @staticmethod
    def from_urls(urls: list[str], limit: int | None = None) -> list[Campaign]:
        unique: dict[str, Campaign] = {}
        for value in urls:
            url = normalize_campaign_url(value)
            unique.setdefault(url, Campaign(id=url.rsplit("/", 1)[1], url=url))
            if limit is not None and len(unique) > limit:
                raise ConfigurationError("Too many campaigns for one run.")
        return list(unique.values())

    @staticmethod
    def discover(browser=None, max_pages=None, limit=None, should_stop=lambda: False,
                 progress=None) -> DiscoveryResult:
        """Scroll the official list until no new cards load at its stable bottom.

        Uses only observed list DOM anchors and normal page scrolling. It does
        not call APIs, infer participation status, or click any action button.
        A cap or stable loaded DOM is not proof that the whole site was scanned.
        """
        if browser is None:
            raise ConfigurationError('Discovery is unavailable without an open official list browser.')
        if any(v is not None and (type(v) is not int or v < 1) for v in (max_pages, limit)):
            raise ConfigurationError('Discovery bounds are invalid.')
        page = browser.page
        address = urlsplit(page.url)
        if address.scheme != 'https' or address.netloc != OFFICIAL_HOST or address.path.rstrip('/') not in ('/fundraisings/now', '/fundraisings'):
            raise ConfigurationError('Open the official campaign list before discovery.')
        unique = {}
        stable = 0
        previous_height = None
        completed = False
        started = monotonic()

        def check():
            if should_stop():
                raise StopRequested()
            browser.check_guard()
            if monotonic() - started > 300:
                raise ConfigurationError('The list did not finish loading within five minutes; no complete list registered.')

        def snapshot():
            check()
            current_address = urlsplit(page.url)
            if (current_address.scheme != 'https' or current_address.netloc != OFFICIAL_HOST
                    or current_address.path.rstrip('/') not in ('/fundraisings/now', '/fundraisings')):
                raise ConfigurationError('The official campaign list is no longer open.')
            records = page.locator('a[href]').evaluate_all('''els => els.filter(a => a.getClientRects().length && getComputedStyle(a).visibility !== 'hidden').map(a => ({url:a.href, title:a.innerText}))''')
            check()
            for record in records:
                try:
                    url = normalize_campaign_url(record['url'])
                except (ConfigurationError, KeyError, TypeError):
                    continue
                title = ' '.join(str(record.get('title', '')).split())[:200]
                if url not in unique:
                    unique[url] = Campaign(id=url.rsplit('/', 1)[1], url=url, title=title or '공식 모금함')
                if limit is not None and len(unique) >= limit:
                    break

        for round_index in count():
            check()
            before = len(unique)
            # Allow the initial React render and each scroll load a bounded time.
            deadline = monotonic() + (5 if round_index == 0 else 2)
            while True:
                snapshot()
                if len(unique) > before or (limit is not None and len(unique) >= limit) or monotonic() >= deadline:
                    break
                browser.pump_events(200)
                check()
            result = DiscoveryResult(tuple(unique.values()), True, round_index + 1)
            if progress:
                progress(result)
            check()
            if limit is not None and len(unique) >= limit:
                return result
            position = page.evaluate('''() => ({
                height: document.documentElement.scrollHeight,
                bottom: window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 4
            })''')
            stable = stable + 1 if len(unique) == before and position['bottom'] and position['height'] == previous_height else 0
            previous_height = position['height']
            if stable >= 2:
                completed = True
                break
            if max_pages is not None and round_index + 1 >= max_pages:
                break
            check()
            page.evaluate('window.scrollTo(0, document.documentElement.scrollHeight)')
            browser.pump_events(200)
        check()
        if not unique:
            raise ConfigurationError('No campaign links appeared. The list may be unavailable or its layout changed; use manual links.')
        return DiscoveryResult(tuple(unique.values()), not completed, round_index + 1)
