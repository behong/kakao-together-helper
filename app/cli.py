import argparse
import importlib.util
from queue import Empty, Queue
import sys
from threading import Thread
from .auth import AuthService
from .browser import reset_profile
from .campaigns import CampaignService, read_links_file
from .config import load_config
from .errors import AppError
from .models import ManualAction, RunnerEvent
from .runner import Runner


def _read_input(prompt: str, browser=None) -> str:
    """Keep Playwright dispatching while console input waits on a daemon thread."""
    if browser is None:
        try:
            return input(prompt)
        except (EOFError, KeyboardInterrupt):
            return "stop"
    replies: Queue[str] = Queue(maxsize=1)

    def read() -> None:
        try:
            replies.put(input(prompt))
        except (EOFError, KeyboardInterrupt):
            replies.put("stop")
        except Exception:
            replies.put("stop")

    Thread(target=read, daemon=True).start()
    while True:
        browser.pump_events(100)
        try:
            return replies.get_nowait()
        except Empty:
            pass


def console_interaction(event: RunnerEvent, browser) -> ManualAction:
    print(event.message)
    if event.campaign:
        print(event.campaign.url)
    print("If CAPTCHA, access restrictions, or expired login appear, choose r and stop this run.")
    while True:
        answer = _read_input("[Enter/n] continue  [s] stop  [r] report restriction: ", browser).strip().lower()
        if answer in ("", "n", "next"):
            return ManualAction.NEXT
        if answer in ("r", "restricted"):
            return ManualAction.RESTRICTED
        if answer in ("s", "stop", "q", "quit"):
            return ManualAction.STOP
        print("Choose Enter, n, s, or r.")


def batch_console_interaction(event: RunnerEvent, browser) -> ManualAction:
    if event.kind != 'review':
        return console_interaction(event, browser)
    print(event.message)
    print(f"Registered campaigns: {len(event.campaigns)}. One cheer per eligible campaign, one account.")
    print('Official platform permission: UNKNOWN. No payments, comments, or shares are included.')
    answer = _read_input('Type BATCH to Start Batch for this run, or Enter to stop: ', browser).strip()
    return ManualAction.BATCH if answer == 'BATCH' else ManualAction.STOP


def _print_event(event: RunnerEvent) -> None:
    if event.kind != "summary":
        print(event.message)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local KakaoTogether helper with a separate explicit batch start.")
    parser.add_argument("--config", help="UTF-8 JSON configuration file")
    parser.add_argument("--mode", default=None, help="Only manual is available")
    parser.add_argument("--url", action="append", default=[], help="Official numeric campaign URL (repeatable)")
    parser.add_argument("--links-file", help="UTF-8 file, one official campaign URL per line")
    parser.add_argument("--login", action="store_true", help="Open the official list for user-controlled login")
    parser.add_argument("--discover", action="store_true", help="Detect manual login, collect and register a bounded official campaign list")
    parser.add_argument("--batch", action="store_true", help="Review registered campaigns and explicitly confirm BATCH for one cheer each")
    parser.add_argument("--reset-profile", action="store_true", help="Delete only the dedicated helper profile after confirmation")
    parser.add_argument("--check", action="store_true", help="Validate configuration and input without opening a browser")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        if args.mode is not None:
            from dataclasses import replace
            config = replace(config, mode=args.mode)
        urls = list(args.url)
        if args.links_file:
            urls.extend(read_links_file(args.links_file))
        campaigns = CampaignService.from_urls(urls, config.max_campaigns)
        if args.check:
            print(f"Configuration and URLs valid. Unique campaigns: {len(campaigns)}.")
            print("Policy: UNKNOWN. Batch requires a separate explicit start. Authentication: UNKNOWN.")
            print("Discovery: available via --discover after confirmed manual login. No browser opened.")
            print("Playwright package: " + ("installed" if importlib.util.find_spec("playwright") else "missing"))
            return 0
        if args.reset_profile:
            print("The dedicated profile may contain your login session. Reset deletes that profile and signs it out locally.")
            confirmed = _read_input("Type RESET to delete the dedicated profile, or Enter to cancel: ") == "RESET"
            if not confirmed:
                print("Profile reset cancelled.")
                return 0
            reset_profile(confirmed=True)
            print("Dedicated profile reset.")
            return 0
        print("Personal local helper. Use the visible official browser UI for login and participation.")
        print(f"Authentication: {AuthService.check_status().value.upper()}; no login state is inferred.")
        if not campaigns and not args.discover:
            print("Opening the official list. Use --discover to detect login and register campaign links automatically.")
        runner = Runner(config, emit=_print_event)
        try:
            summary = runner.run([campaign.url for campaign in campaigns],
                interact=batch_console_interaction if args.batch else console_interaction,
                login=args.login, discover=args.discover, batch=args.batch)
        except KeyboardInterrupt:
            runner.request_stop()
            print("Run interrupted. Browser cleanup completed.")
            return 130
        print(f"This run: targets={summary.total}, opened={summary.opened}, confirmed={summary.confirmed}, "
              f"unknown={summary.unknown}, skipped={summary.skipped}, failed={summary.failed}, cancelled={summary.cancelled}.")
        print("Manual interaction does not establish a confirmed donation. No donation amount is recorded.")
        return 1 if summary.error else 0
    except AppError as error:
        # Application exceptions contain only fixed, reviewed messages.
        print(str(error), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        return 130
    except Exception:
        print("The operation could not be completed. Check local setup and supplied inputs.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
