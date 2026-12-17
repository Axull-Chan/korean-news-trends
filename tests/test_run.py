import pytest

from ingest.run import feeds_for


def test_feeds_for_one_source():
    feeds = feeds_for("yonhap")
    assert feeds and all(f.source == "yonhap" for f in feeds)


def test_feeds_for_all():
    assert len(feeds_for(None)) > len(feeds_for("yonhap"))


def test_unknown_source_is_an_error():
    with pytest.raises(SystemExit, match="unknown source"):
        feeds_for("nope")
