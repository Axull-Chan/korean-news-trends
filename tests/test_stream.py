"""Kafka message format, producer and consumer logic, with fakes (no Kafka needed)."""

import json
from datetime import UTC, datetime

import pytest

from ingest.fetch import RawArticle
from stream.consumer import MAX_ATTEMPTS, process_messages, send_to_dlq
from stream.messages import MessageError, decode, encode
from stream.producer import PublishError, publish

NOW = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
LONG = "반도체 수출이 다시 늘었다. " * 5


def raw(url="https://e.kr/1", title="삼성전자 반도체 투자", summary=LONG, source="yonhap"):
    return RawArticle(source, title, summary, url, datetime(2026, 12, 17, 8, 0, tzinfo=UTC))


class FakeMessage:
    def __init__(self, value, offset=0, error=None):
        self._value, self._offset, self._error = value, offset, error

    def value(self):
        return self._value

    def key(self):
        return b"yonhap"

    def error(self):
        return self._error

    def topic(self):
        return "news.raw"

    def partition(self):
        return 0

    def offset(self):
        return self._offset


class FakeProducer:
    """Confirms every message (or fails them all) like librdkafka would."""

    def __init__(self, fail=False, unconfirmed=0):
        self.sent, self.fail, self.unconfirmed, self._pending = [], fail, unconfirmed, []

    def produce(self, topic, key=None, value=None, on_delivery=None, headers=None):
        self.sent.append({"topic": topic, "key": key, "value": value, "headers": headers})
        if on_delivery:
            self._pending.append(on_delivery)

    def poll(self, timeout):
        return 0

    def flush(self, timeout):
        for cb in self._pending:
            cb("broker down" if self.fail else None, None)
        self._pending.clear()
        return self.unconfirmed


# ---------- message format ----------


def test_encode_decode_round_trip_keeps_korean_and_dates():
    original = raw()
    value = encode(original, NOW)
    assert "삼성전자".encode() in value  # readable, not \\uXXXX escapes
    decoded, fetched_at = decode(value)
    assert decoded == original
    assert fetched_at == NOW


def test_missing_published_at_survives():
    decoded, _ = decode(encode(RawArticle("s", "t", None, "u", None), NOW))
    assert decoded.published_at is None and decoded.summary is None


@pytest.mark.parametrize(
    "value",
    [
        b"not json",
        b"",
        None,
        b"[]",
        json.dumps({"schema_version": 99}).encode(),
        json.dumps({"schema_version": 1, "source": "x"}).encode(),  # missing fields
    ],
)
def test_bad_messages_raise_message_error(value):
    with pytest.raises(MessageError):
        decode(value)


# ---------- producer ----------


def test_publish_keys_by_source_and_returns_count():
    producer = FakeProducer()
    n = publish([raw("https://e.kr/1"), raw("https://e.kr/2", source="donga")], NOW, producer)
    assert n == 2
    assert [m["key"] for m in producer.sent] == ["yonhap", "donga"]
    assert all(m["topic"] == "news.raw" for m in producer.sent)


def test_publish_raises_when_kafka_rejects():
    with pytest.raises(PublishError, match="broker down"):
        publish([raw()], NOW, FakeProducer(fail=True))


def test_publish_raises_when_not_confirmed_in_time():
    with pytest.raises(PublishError, match="1 unconfirmed"):
        publish([raw()], NOW, FakeProducer(unconfirmed=1))


# ---------- consumer ----------


def test_consumer_processes_good_messages_and_dedupes_by_url():
    msgs = [
        FakeMessage(encode(raw("https://e.kr/1?utm_source=x"), NOW), 0),
        FakeMessage(encode(raw("https://e.kr/1"), NOW), 1),  # same article after URL cleanup
        FakeMessage(encode(raw("https://e.kr/2", summary="짧은 요약"), NOW), 2),
    ]
    result = process_messages(msgs)
    assert result.received == 3
    assert [a.url for a in result.articles] == ["https://e.kr/1", "https://e.kr/2"]
    assert "반도체" in result.articles[0].keywords
    assert result.dead == []


def test_malformed_message_goes_to_dlq_and_the_rest_still_flow():
    msgs = [
        FakeMessage(encode(raw("https://e.kr/1"), NOW), 0),
        FakeMessage(b"{broken", 1),
        FakeMessage(encode(raw("https://e.kr/2", summary="다른 기사"), NOW), 2),
    ]
    result = process_messages(msgs)
    assert len(result.articles) == 2
    assert [(m.offset(), err.split(":")[0]) for m, err in result.dead] == [(1, "decode")]


def test_processing_error_is_retried_then_sent_to_dlq():
    calls = []

    def flaky(raw_article, fetched_at):
        calls.append(raw_article.url)
        if raw_article.url.endswith("/bad"):
            raise RuntimeError("kiwi crashed")
        from process.pipeline import to_article

        return to_article(raw_article, fetched_at)

    msgs = [
        FakeMessage(encode(raw("https://e.kr/bad"), NOW), 0),
        FakeMessage(encode(raw("https://e.kr/ok", summary="정상"), NOW), 1),
    ]
    result = process_messages(msgs, convert=flaky)
    assert calls.count("https://e.kr/bad") == MAX_ATTEMPTS
    assert [a.url for a in result.articles] == ["https://e.kr/ok"]
    assert "kiwi crashed" in result.dead[0][1]


def test_photo_posts_are_dropped_not_dead():
    result = process_messages([FakeMessage(encode(raw(title="[포토] 첫눈"), NOW))])
    assert result.articles == [] and result.dead == [] and result.received == 1


def test_dlq_keeps_original_value_and_error_headers():
    producer = FakeProducer()
    msg = FakeMessage(b"{broken", 7)
    send_to_dlq(producer, [(msg, "decode: bad json")])
    sent = producer.sent[0]
    assert sent["topic"] == "news.raw.dlq" and sent["value"] == b"{broken"
    assert sent["headers"]["error"] == b"decode: bad json"
    assert sent["headers"]["source_offset"] == b"7"


def test_dlq_write_failure_stops_the_consumer():
    with pytest.raises(RuntimeError, match="DLQ"):
        send_to_dlq(FakeProducer(unconfirmed=1), [(FakeMessage(b"x"), "decode: x")])


def test_dlq_size_comes_from_kafka_offsets():
    from confluent_kafka import KafkaException

    from stream.consumer import dlq_size

    class FakeConsumer:
        def __init__(self, fail=False):
            self.fail = fail

        def get_watermark_offsets(self, tp, timeout):
            if self.fail:
                raise KafkaException("down")
            return 3, 5  # 2 messages left after retention removed the first 3

    assert dlq_size(FakeConsumer()) == 2
    assert dlq_size(FakeConsumer(fail=True)) is None
