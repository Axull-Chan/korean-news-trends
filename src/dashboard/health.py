"""Turn the consumer's status row into a traffic light for the dashboard (no Streamlit here)."""

from datetime import datetime

# The consumer writes its status at least every 30 s while it is alive
STALE_AFTER_SECONDS = 120
# A normal 10-minute Airflow run publishes ~900 items; more than this waiting = falling behind
BEHIND_LAG = 2000


def pipeline_health(status: dict | None, now: datetime) -> tuple[str, str]:
    """Return (level, message); level is "ok", "warning" or "error"."""
    if status is None:
        return "warning", "The Kafka consumer has not reported yet."
    age = (now - status["updated_at"]).total_seconds()
    if age > STALE_AFTER_SECONDS:
        return "error", f"Consumer silent for {age / 60:.0f} min: is it running?"
    lag = status["lag"]
    if lag is not None and lag > BEHIND_LAG:
        return "warning", f"Consumer is behind: {lag:,} messages waiting in Kafka."
    if status["dlq_total"]:
        return "warning", f"{status['dlq_total']} message(s) in the DLQ (`make dlq` shows them)."
    return "ok", "Pipeline healthy."
