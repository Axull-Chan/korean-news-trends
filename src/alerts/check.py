"""macOS notifications for the news pipeline. Run once a minute by launchd.

    python -m alerts.check            check once (what launchd runs)
    python -m alerts.check --test     send a test notification
    python -m alerts.check install    run every minute from now on (and after login)
    python -m alerts.check uninstall  stop it

It reads the same JSON API as the web UI, so alerts follow the same rules as the status
dot: a notification when the pipeline turns yellow or red, a reminder every few hours
while it stays that way, one when it is healthy again, and one when a big story breaks
(covered by many outlets within a few hours). Standard library only.
"""

import contextlib
import json
import os
import plistlib
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

API = os.getenv("NEWS_API", "http://localhost:8000")
ROOT = Path(__file__).resolve().parents[2]  # the project folder
STATE_FILE = Path(os.getenv("ALERTS_STATE", ROOT / ".alerts" / "state.json"))
LABEL = "com.korean-news-trends.alerts"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"

CONFIRM_CHECKS = 2  # a new status must hold for 2 checks (~2 min): no alert for a blip
SLEPT_AFTER = timedelta(minutes=3)  # checks run every minute: a longer pause = was asleep
REMIND_EVERY = timedelta(hours=6)  # while still yellow or red
BIG_STORY_OUTLETS = 7  # a story this many of the 15 outlets cover...
BIG_STORY_WITHIN = timedelta(hours=6)  # ...counted only while its first report is this recent
KST = ZoneInfo("Asia/Seoul")
QUIET_UNTIL = timedelta(hours=7)  # big stories from 00:00 KST on wait for one summary then
SUMMARY_STORIES = 2  # headlines named in it; macOS cuts off longer notifications
REMEMBER_STORIES = 50

TITLES = {
    "error": "🔴 News pipeline down",
    "warning": "🟡 News pipeline needs attention",
    "ok": "✅ News pipeline healthy again",
}


@dataclass
class Notice:
    title: str
    message: str


def fresh_state() -> dict:
    return {
        "level": None,  # last announced level; None before the first confirmed check
        "candidate": None,  # level seen on the latest checks, waiting for confirmation
        "seen": 0,  # consecutive checks with the candidate level
        "checked_at": None,  # last check (ISO), to notice that the computer slept
        "notified_at": None,  # last health notification (ISO), for reminders
        "night": False,  # an overnight summary is still to be sent
        "held": [],  # big stories waiting for it
        "stories": None,  # article ids of big stories already announced; None = not seeded
    }


def decide_health(state: dict, level: str, message: str, now: datetime) -> list[Notice]:
    """Update `state` with one check's level; return the notifications to send."""
    if level == state["candidate"]:
        state["seen"] += 1
    else:
        state["candidate"], state["seen"] = level, 1
    if state["seen"] < CONFIRM_CHECKS:
        return []
    previous = state["level"]
    if level == previous:
        if level != "ok" and state["notified_at"]:
            last = datetime.fromisoformat(state["notified_at"])
            if now - last >= REMIND_EVERY:
                state["notified_at"] = now.isoformat()
                hours = (now - last).total_seconds() / 3600
                return [Notice(TITLES[level], f"Still, after {hours:.0f} h: {message}")]
        return []
    state["level"] = level
    if level == "ok":
        state["notified_at"] = None
        # first check ever: nothing to report; after yellow/red: say it recovered
        return [Notice(TITLES["ok"], message)] if previous else []
    state["notified_at"] = now.isoformat()
    return [Notice(TITLES[level], message)]


def last_midnight(now: datetime) -> datetime:
    return now.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0)


def overnight_summary(held: list[dict]) -> list[Notice]:
    if not held:
        return []
    held = sorted(held, key=lambda s: -s["outlets"])
    if len(held) == 1:
        return [Notice(f"📰 Overnight: {held[0]['outlets']} outlets", held[0]["title"])]
    lines = [f"{s['title']} ({s['outlets']} outlets)" for s in held[:SUMMARY_STORIES]]
    if len(held) > SUMMARY_STORIES:
        lines.append(f"and {len(held) - SUMMARY_STORIES} more")
    return [Notice(f"📰 {len(held)} big stories overnight", "\n".join(lines))]


def decide_night(
    state: dict, stories: list[dict], now: datetime, last_check: datetime | None, wait: bool
) -> list[Notice]:
    """decide_stories(), but quiet at night: hold the stories, then send one summary.

    The summary also covers a night the computer slept through, and waits (`wait`) until
    the first fetch after waking up.
    """
    morning = last_midnight(now) + QUIET_UNTIL
    if now < morning or (last_check and last_check < morning):
        state["night"] = True
    if not state["night"]:
        return decide_stories(state, stories, now)
    # reach back to midnight, so nothing from the night is too old by the time we look
    within = max(BIG_STORY_WITHIN, now - last_midnight(now))
    decide_stories(state, stories, now, within=within, hold=True)
    if now < morning or wait:
        return []
    held, state["held"], state["night"] = state["held"], [], False
    return overnight_summary(held)


def decide_stories(
    state: dict,
    stories: list[dict],
    now: datetime,
    within: timedelta = BIG_STORY_WITHIN,
    hold: bool = False,
) -> list[Notice]:
    """Announce each big, fresh story once, or with `hold` keep it in state["held"].

    The first run only remembers what is there.
    """
    big = [
        s
        for s in stories
        if len(s["sources"]) >= BIG_STORY_OUTLETS
        and now - datetime.fromisoformat(s["first"]) <= within
    ]
    seeding = state["stories"] is None
    known = [set(ids) for ids in state["stories"] or []]
    notices = []
    for s in big:
        ids = {a["id"] for a in s["articles"]}
        if any(ids & k for k in known):
            continue  # the same story, maybe grown or regrouped since
        known.append(ids)
        if hold and not seeding:
            state["held"].append({"title": s["title"], "outlets": len(s["sources"])})
        elif not seeding:
            minutes = (now - datetime.fromisoformat(s["first"])).total_seconds() / 60
            notices.append(
                Notice(
                    f"📰 Big story: {len(s['sources'])} outlets",
                    f"{s['title']} ({s['article_count']} articles in {minutes / 60:.0f} h)"
                    if minutes >= 90
                    else f"{s['title']} ({s['article_count']} articles in {minutes:.0f} min)",
                )
            )
    state["stories"] = [sorted(k) for k in known][-REMEMBER_STORIES:]
    return notices


def fetch(path: str):
    with urllib.request.urlopen(API + path, timeout=10) as r:
        return json.load(r)


def notify(n: Notice) -> None:
    # Text goes in as arguments, never into the script: a headline cannot run AppleScript.
    script = (
        "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"
    )
    subprocess.run(["osascript", "-e", script, n.title, n.message], check=True)


def check(now: datetime | None = None) -> list[Notice]:
    now = now or datetime.now(UTC)
    state = fresh_state()
    if STATE_FILE.exists():
        state.update(json.loads(STATE_FILE.read_text()))
    try:
        health = fetch("/api/health")
        level, message = health["level"], health["message"]
    except OSError as e:
        level, message = "error", f"Can't reach the news API at {API} ({e}). Is Docker running?"
        health = {}
    last_check = datetime.fromisoformat(state["checked_at"]) if state["checked_at"] else None
    if last_check and now - last_check > SLEPT_AFTER:
        state["candidate"], state["seen"] = None, 0  # confirm again: don't judge by old checks
    state["checked_at"] = now.isoformat()
    # right after waking up nothing is known yet: neither "down" nor "healthy again"
    notices = [] if health.get("catching_up") else decide_health(state, level, message, now)
    if level != "error":
        # an unreachable API is already covered by the health check above
        with contextlib.suppress(OSError):
            stories = fetch("/api/stories?window=24h&limit=20")["stories"]
            wait = health.get("catching_up", False)
            notices += decide_night(state, stories, now, last_check, wait)
    STATE_FILE.parent.mkdir(exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=1))
    for n in notices:
        notify(n)
        print(f"{now:%Y-%m-%d %H:%M} notified: {n.title} | {n.message}", flush=True)
    return notices


def install() -> None:
    log = STATE_FILE.parent / "alerts.log"
    STATE_FILE.parent.mkdir(exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(
        plistlib.dumps(
            {
                "Label": LABEL,
                "ProgramArguments": [sys.executable, "-m", "alerts.check"],
                "WorkingDirectory": str(ROOT),
                "StartInterval": 60,
                "RunAtLoad": True,
                "StandardOutPath": str(log),
                "StandardErrorPath": str(log),
            }
        )
    )
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)
    subprocess.run(["launchctl", "bootstrap", domain, str(PLIST)], check=True)
    print(f"Installed: checks every minute (also after login). Log: {log}")


def uninstall() -> None:
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
    PLIST.unlink(missing_ok=True)
    print("Uninstalled: no more checks or notifications.")


def main() -> None:
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--test":
        notify(Notice("📰 Korean News Trends", "Test notification: alerts can reach you."))
    elif arg == "install":
        install()
    elif arg == "uninstall":
        uninstall()
    elif arg:
        sys.exit(__doc__)
    else:
        check()


if __name__ == "__main__":
    main()
