"""Publish raw feed items to Kafka (what each Airflow task does)."""

import logging
from datetime import datetime

from confluent_kafka import Producer

from ingest.fetch import RawArticle
from stream.messages import RAW_TOPIC, bootstrap_servers, encode

log = logging.getLogger(__name__)


class PublishError(RuntimeError):
    pass


def make_producer() -> Producer:
    return Producer(
        {
            "bootstrap.servers": bootstrap_servers(),
            "acks": "all",  # only count a message as sent once Kafka has stored it
            "enable.idempotence": True,  # librdkafka's own retries never create duplicates
            "linger.ms": 50,  # small wait so messages go out in batches
            "compression.type": "zstd",
            "message.timeout.ms": 30_000,  # give up on a message after 30 s
        }
    )


def publish(
    items: list[RawArticle],
    fetched_at: datetime,
    producer: Producer | None = None,
    topic: str = RAW_TOPIC,
    flush_timeout: float = 40.0,
) -> int:
    """Send every item and wait until Kafka confirms all of them.

    Raises PublishError if anything was not confirmed, so the Airflow task fails and retries.
    (A retry may send some items twice; the consumer skips URLs it has already stored.)
    """
    producer = producer or make_producer()
    failures: list[str] = []

    def on_delivery(err, msg):
        if err is not None:
            failures.append(str(err))

    for raw in items:
        producer.produce(
            topic, key=raw.source, value=encode(raw, fetched_at), on_delivery=on_delivery
        )
        producer.poll(0)  # run delivery callbacks for messages already confirmed

    not_confirmed = producer.flush(flush_timeout)
    if failures or not_confirmed:
        raise PublishError(
            f"{len(failures)} failed, {not_confirmed} unconfirmed of {len(items)}"
            + (f"; first error: {failures[0]}" if failures else "")
        )
    log.info("published %d items to %s", len(items), topic)
    return len(items)
