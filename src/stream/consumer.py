"""Always-on consumer: news.raw -> clean -> keywords -> Postgres.

Delivery is at-least-once: Kafka offsets are committed only after Postgres has committed
the batch. If the consumer dies in between, the batch is read again and the duplicates are
skipped (articles.url is UNIQUE). Nothing is lost while Postgres is down: the consumer keeps
retrying the same batch and Kafka keeps the newer messages (24 h retention).

A message that can never be processed goes to news.raw.dlq with the error in its headers,
so one bad message cannot block everything behind it.
"""

import logging
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import psycopg
from confluent_kafka import Consumer, KafkaException, Producer, TopicPartition

from db.connection import apply_schema, connect
from db.repository import save_articles, save_pipeline_status
from ingest.fetch import RawArticle
from process.clean import Article
from process.pipeline import dedupe, to_article
from stream.messages import DLQ_TOPIC, RAW_TOPIC, MessageError, bootstrap_servers, decode

log = logging.getLogger("consumer")

GROUP_ID = "news-consumer"
BATCH_SIZE = 200
BATCH_WAIT_SECONDS = 2.0
MAX_ATTEMPTS = 3  # tries per message before it goes to the DLQ
STATUS_EVERY_SECONDS = 30
MAX_DB_RETRY_DELAY = 30
# Touched on every loop; the Compose healthcheck fails if it gets old (= consumer stuck)
HEARTBEAT_FILE = Path("/tmp/consumer-heartbeat")


class StopRequested(Exception):
    pass


@dataclass
class BatchResult:
    articles: list[Article] = field(default_factory=list)
    dead: list[tuple[object, str]] = field(default_factory=list)  # (message, error)
    received: int = 0


def process_messages(
    msgs: list,
    convert: Callable[[RawArticle, datetime], Article | None] = to_article,
) -> BatchResult:
    """Decode and process a batch. Never raises for a bad message: it ends up in `dead`."""
    result = BatchResult()
    kept: list[Article] = []
    for msg in msgs:
        if msg.error():
            log.warning("kafka error on message: %s", msg.error())
            continue
        result.received += 1
        try:
            raw, fetched_at = decode(msg.value())
        except MessageError as exc:
            result.dead.append((msg, f"decode: {exc}"))
            continue

        error = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                article = convert(raw, fetched_at)
                error = None
                break
            except Exception as exc:
                error = exc
                log.warning("processing failed (attempt %d/%d): %s", attempt, MAX_ATTEMPTS, exc)
        if error is not None:
            result.dead.append((msg, f"process: {type(error).__name__}: {error}"))
        elif article is not None:
            kept.append(article)

    result.articles = dedupe(kept)
    return result


def send_to_dlq(producer: Producer, dead: list[tuple[object, str]], topic: str = DLQ_TOPIC) -> None:
    for msg, error in dead:
        log.error("-> DLQ: %s[%d]@%d %s", msg.topic(), msg.partition(), msg.offset(), error)
        producer.produce(
            topic,
            key=msg.key(),
            value=msg.value(),
            headers={
                "error": error.encode(),
                "source_topic": msg.topic().encode(),
                "source_partition": str(msg.partition()).encode(),
                "source_offset": str(msg.offset()).encode(),
            },
        )
    if dead and producer.flush(10) != 0:
        # Don't commit offsets for messages we could not park: crash and get them again
        raise RuntimeError("could not write to the DLQ")


class Store:
    """One Postgres connection, reopened after it breaks."""

    def __init__(self, group_id: str = GROUP_ID) -> None:
        self.conn: psycopg.Connection | None = None
        self.group_id = group_id

    def _connection(self) -> psycopg.Connection:
        if self.conn is None or self.conn.closed or self.conn.broken:
            self.close()
            self.conn = connect()
            apply_schema(self.conn)
        return self.conn

    def save(self, articles: list[Article]) -> int:
        return save_articles(self._connection(), articles)

    def save_status(self, **status) -> None:
        save_pipeline_status(self._connection(), self.group_id, **status)

    def close(self) -> None:
        if self.conn is not None and not self.conn.closed:
            self.conn.close()
        self.conn = None


def retry_db(fn: Callable, stop: threading.Event, store: Store):
    """Run fn until Postgres accepts it. Waits 1, 2, 4 ... 30 s between tries."""
    delay = 1
    while True:
        try:
            return fn()
        except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
            store.close()
            log.warning("postgres unavailable, retrying in %ds: %s", delay, exc)
            heartbeat()  # waiting for the database is not "stuck"
            if stop.wait(delay):
                raise StopRequested from exc
            delay = min(delay * 2, MAX_DB_RETRY_DELAY)


def heartbeat() -> None:
    HEARTBEAT_FILE.touch()


def consumer_lag(consumer: Consumer) -> int | None:
    """Messages in Kafka not yet processed, over all partitions this consumer owns."""
    try:
        parts = consumer.assignment()
        if not parts:
            return None
        positions = consumer.position(parts)
        committed = consumer.committed(parts, timeout=5)
        lag = 0
        for pos, com in zip(positions, committed, strict=True):
            low, high = consumer.get_watermark_offsets(pos, timeout=5)
            offset = pos.offset if pos.offset >= 0 else com.offset
            lag += high - (offset if offset >= 0 else low)
        return lag
    except KafkaException as exc:
        log.warning("could not read lag: %s", exc)
        return None


def dlq_size(consumer: Consumer, topic: str = DLQ_TOPIC) -> int | None:
    """Messages currently kept in the DLQ (7-day retention), read from Kafka itself.

    Survives consumer restarts, unlike a counter kept in memory.
    """
    try:
        low, high = consumer.get_watermark_offsets(TopicPartition(topic, 0), timeout=5)
        return high - low
    except KafkaException as exc:
        log.warning("could not read DLQ size: %s", exc)
        return None


def make_consumer(group_id: str = GROUP_ID) -> Consumer:
    return Consumer(
        {
            "bootstrap.servers": bootstrap_servers(),
            "group.id": group_id,
            "auto.offset.reset": "earliest",  # first start: read everything still in Kafka
            "enable.auto.commit": False,  # we commit after Postgres has the data
            # If Postgres is down longer than this, Kafka assumes we died and we rejoin
            # afterwards; the uncommitted batch is then delivered again (harmless).
            "max.poll.interval.ms": 600_000,
        }
    )


def run(
    stop: threading.Event,
    topic: str = RAW_TOPIC,
    dlq_topic: str = DLQ_TOPIC,
    group_id: str = GROUP_ID,
) -> None:
    consumer = make_consumer(group_id)
    dlq = Producer({"bootstrap.servers": bootstrap_servers(), "acks": "all"})
    store = Store(group_id)
    totals = {"processed_total": 0, "inserted_total": 0}
    last_message_at = None
    last_status = 0.0

    consumer.subscribe([topic])
    log.info("consuming %s as group %s", topic, group_id)
    try:
        while not stop.is_set():
            msgs = consumer.consume(BATCH_SIZE, BATCH_WAIT_SECONDS)
            heartbeat()
            if msgs:
                result = process_messages(msgs)
                send_to_dlq(dlq, result.dead, dlq_topic)
                inserted = retry_db(lambda r=result: store.save(r.articles), stop, store)
                try:
                    consumer.commit(asynchronous=False)
                except KafkaException as exc:
                    # Batch is stored; it will be redelivered and skipped as duplicates
                    log.warning("offset commit failed: %s", exc)
                totals["processed_total"] += result.received
                totals["inserted_total"] += inserted
                last_message_at = datetime.now().astimezone()
                log.info(
                    "batch: %d messages, %d articles, %d new, %d to DLQ",
                    result.received,
                    len(result.articles),
                    inserted,
                    len(result.dead),
                )

            if msgs or time.monotonic() - last_status > STATUS_EVERY_SECONDS:
                status = dict(
                    totals,
                    lag=consumer_lag(consumer),
                    dlq_total=dlq_size(consumer, dlq_topic),
                    last_message_at=last_message_at,
                )
                try:
                    store.save_status(**status)
                except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                    store.close()
                    log.warning("could not save status: %s", exc)
                last_status = time.monotonic()
    except StopRequested:
        log.info("stopping while waiting for postgres; batch will be redelivered")
    finally:
        consumer.close()  # leave the group cleanly so a restart takes over at once
        store.close()
        log.info("stopped")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):  # docker stop sends SIGTERM
        signal.signal(sig, lambda *_: stop.set())
    run(stop)


if __name__ == "__main__":
    main()
