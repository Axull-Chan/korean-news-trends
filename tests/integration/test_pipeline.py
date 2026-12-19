"""End to end against the REAL Kafka and Postgres of the running stack.

    make integration        (needs `docker compose up -d`)

Uses its own throwaway topics, consumer group and URLs under https://integration.test/,
and deletes everything it created afterwards, so it never touches real news data.
"""

import os
import threading
import time
import uuid
from datetime import UTC, datetime

import pytest

pytestmark = pytest.mark.integration

confluent_kafka = pytest.importorskip("confluent_kafka")
from confluent_kafka import Consumer, Producer  # noqa: E402
from confluent_kafka.admin import AdminClient, NewTopic  # noqa: E402

from db.connection import apply_schema, connect  # noqa: E402
from ingest.fetch import RawArticle  # noqa: E402
from stream import consumer as consumer_mod  # noqa: E402
from stream.messages import bootstrap_servers  # noqa: E402
from stream.producer import publish  # noqa: E402

RUN = uuid.uuid4().hex[:8]
TOPIC, DLQ, GROUP = f"it.{RUN}.raw", f"it.{RUN}.dlq", f"it-{RUN}"
URL_PREFIX = f"https://integration.test/{RUN}/"
SOURCE = "integration_test"


@pytest.fixture(scope="module")
def stack():
    admin = AdminClient({"bootstrap.servers": bootstrap_servers()})
    try:
        admin.list_topics(timeout=5)
        connect().close()
    except Exception as exc:
        if os.getenv("CI"):  # on GitHub a skipped test would look like a pass
            pytest.fail(f"stack not running ({exc})")
        pytest.skip(f"stack not running ({exc}); start it with `docker compose up -d`")
    for f in admin.create_topics([NewTopic(TOPIC, 2, 1), NewTopic(DLQ, 1, 1)]).values():
        f.result()
    yield
    for f in admin.delete_topics([TOPIC, DLQ]).values():
        f.result()
    for f in admin.delete_consumer_groups([GROUP, f"{GROUP}-check"]).values():
        f.result()
    with connect() as conn:
        conn.execute("DELETE FROM articles WHERE url LIKE %s", (URL_PREFIX + "%",))
        conn.execute("DELETE FROM pipeline_status WHERE consumer = %s", (GROUP,))


def stored_urls() -> set[str]:
    with connect() as conn:
        rows = conn.execute("SELECT url FROM articles WHERE url LIKE %s", (URL_PREFIX + "%",))
        return {r[0] for r in rows}


def test_publish_consume_store_and_dlq(stack):
    now = datetime.now(UTC)
    items = [
        RawArticle(SOURCE, f"통합 테스트 기사 {i}", f"요약 {i} {RUN}", f"{URL_PREFIX}{i}", now)
        for i in range(3)
    ]
    assert publish(items, now, topic=TOPIC) == 3
    # Same items again: at-least-once redelivery must not create duplicates
    assert publish(items, now, topic=TOPIC) == 3
    bad = Producer({"bootstrap.servers": bootstrap_servers()})
    bad.produce(TOPIC, key=SOURCE, value=b"{not json")
    assert bad.flush(10) == 0

    with connect() as conn:
        apply_schema(conn)
    stop = threading.Event()
    worker = threading.Thread(
        target=consumer_mod.run,
        args=(stop,),
        kwargs={"topic": TOPIC, "dlq_topic": DLQ, "group_id": GROUP},
    )
    worker.start()
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and len(stored_urls()) < 3:
            time.sleep(1)
    finally:
        stop.set()
        worker.join(30)
    assert not worker.is_alive(), "consumer did not stop on request"

    assert stored_urls() == {f"{URL_PREFIX}{i}" for i in range(3)}

    with connect() as conn:
        n_keywords = conn.execute(
            "SELECT count(*) FROM article_keywords k JOIN articles a ON a.id = k.article_id "
            "WHERE a.url LIKE %s",
            (URL_PREFIX + "%",),
        ).fetchone()[0]
        status = conn.execute(
            "SELECT processed_total, inserted_total FROM pipeline_status WHERE consumer = %s",
            (GROUP,),
        ).fetchone()
    assert n_keywords > 0
    assert status == (7, 3)  # 6 good (3 twice) + 1 bad received; only 3 new rows

    dlq = Consumer(
        {
            "bootstrap.servers": bootstrap_servers(),
            "group.id": f"{GROUP}-check",
            "auto.offset.reset": "earliest",
        }
    )
    dlq.subscribe([DLQ])
    msg = None
    for _ in range(20):
        msg = dlq.poll(1.0)
        if msg is not None and not msg.error():
            break
    dlq.close()
    assert msg is not None and msg.value() == b"{not json"
    assert dict(msg.headers())["error"].startswith(b"decode:")
