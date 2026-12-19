"""Traffic-light rules for the pipeline status shown in the web UI (dot and panel)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from process.coverage import Spans, collected_time

# The consumer writes its status at least every 30 s while it is alive
STALE_AFTER_SECONDS = 120
# A normal 10-minute Airflow run publishes ~900 items; more than this waiting = falling behind
BEHIND_LAG = 2000
# Every 10-minute run sends all feed items to Kafka, new or not. Nothing for this long
# (while the computer is awake) = two runs missed
NO_FETCH_AFTER = timedelta(minutes=25)
CATCHING_UP = "Catching up after sleep or a restart: the next fetch runs within 10 minutes."


# A source is "stale" when it has been silent long enough that, at its usual rate, we
# would have expected this many new articles. At 6 the chance that a healthy source is
# this quiet by pure chance is about 0.25 % (Poisson). Nights are not counted (see
# without_nights), but other lulls can trigger it, which is why it is only a warning.
STALE_EXPECTED_ARTICLES = 6
STALE_MIN_SILENCE = timedelta(minutes=30)  # never flag fast sources after a single empty run
STALE_MIN_HISTORY = timedelta(hours=6)  # need some history to know the usual rate


# Backups run nightly; a bit more than a day of slack before warning
BACKUP_MAX_AGE = timedelta(hours=26)


def newest_backup(backup_dir: Path, db: str) -> datetime | None:
    """Time of the newest finished dump of `db` (written by scripts/backup.sh), or None."""
    dumps = list(backup_dir.glob(f"{db}_*.dump"))  # half-written files start with "."
    if not dumps:
        return None
    return datetime.fromtimestamp(max(p.stat().st_mtime for p in dumps), tz=UTC)


@dataclass(frozen=True)
class StaleSource:
    source: str
    silent_hours: float
    usual_per_hour: float


def stale_sources(rows: list[dict], now: datetime, spans: Spans | None = None) -> list[StaleSource]:
    """Sources whose feed seems to have stopped updating although their tasks succeed.

    Each row: source, last_new (last time a NEW article was stored), since (start of the
    rate window), published (articles published since then). With `spans` (collected time,
    see process/coverage.py) only silence we could have noticed counts: a source cannot
    be blamed for the hours when nothing was fetched, nor (the API cuts them out of the
    spans) for nights. The reported silence is this counted time, not the clock time.
    """
    out = []
    for r in rows:
        history = now - r["since"]
        silence = now - r["last_new"]
        if spans is not None:
            silence = collected_time(spans, r["last_new"], now)
        if history < STALE_MIN_HISTORY or silence < STALE_MIN_SILENCE:
            continue
        per_hour = r["published"] / (history.total_seconds() / 3600)
        if per_hour * silence.total_seconds() / 3600 >= STALE_EXPECTED_ARTICLES:
            out.append(StaleSource(r["source"], silence.total_seconds() / 3600, per_hour))
    return sorted(out, key=lambda s: -s.silent_hours)


def pipeline_health(
    status: dict | None,
    now: datetime,
    stale: list[StaleSource] = (),
    last_backup: datetime | None = None,
    awake_since: datetime | None = None,
) -> tuple[str, str]:
    """Return (level, message); level is "ok", "warning" or "error".

    Silence only counts from `awake_since` on (None = always awake), so waking up is not
    reported as a failure, but a consumer or Airflow that stays silent afterwards is.
    """
    if status is None:
        return "warning", "The Kafka consumer has not reported yet."
    awake = now - awake_since if awake_since else timedelta.max
    stale_after = timedelta(seconds=STALE_AFTER_SECONDS)
    silent = now - status["updated_at"]
    if silent > stale_after:
        if awake <= stale_after:
            return "ok", CATCHING_UP
        minutes = silent.total_seconds() / 60
        return "error", f"Consumer silent for {minutes:.0f} min: is it running?"
    last_batch = status.get("last_message_at")
    if last_batch and now - last_batch > NO_FETCH_AFTER:
        if awake <= NO_FETCH_AFTER:
            return "ok", CATCHING_UP
        minutes = (now - last_batch).total_seconds() / 60
        return "error", f"Nothing fetched for {minutes:.0f} min: is Airflow running?"
    lag = status["lag"]
    if lag is not None and lag > BEHIND_LAG:
        return "warning", f"Consumer is behind: {lag:,} messages waiting in Kafka."
    if status["dlq_total"]:
        return "warning", f"{status['dlq_total']} message(s) in the DLQ (`make dlq` shows them)."
    if stale:
        names = ", ".join(
            f"{s.source} for {s.silent_hours:.1f} h (usually ~{s.usual_per_hour:.1f}/h)"
            for s in stale
        )
        return "warning", f"No new articles from {names}. The feed may be stuck on their side."
    # No backup at all is normal on a fresh install (first one runs at 03:00 KST), so only
    # an OLD backup is a warning: it means the nightly backup has stopped working.
    if last_backup is not None and now - last_backup > BACKUP_MAX_AGE:
        hours = (now - last_backup).total_seconds() / 3600
        return "warning", f"Last backup is {hours:.0f} h old: check the news_backup DAG in Airflow."
    return "ok", "Pipeline healthy."
