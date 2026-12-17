"""Ingest Korean news RSS every 10 minutes, one task per news source.

Each source is its own mapped task instance, so a broken feed only fails (and retries)
its own task; every other source is still fetched and stored in the same run.
"""

import importlib.util
import shlex
import sys
from datetime import datetime, timedelta

from airflow.sdk import dag, get_current_context, task

NEWS_SRC = "/opt/news/src"
NEWS_INGEST = "/opt/news-venv/bin/news-ingest"


def _load_sources() -> list[str]:
    """Read source names from the app's feeds.py, so the list is never duplicated here.

    Loaded straight from the file: the app's packages are not importable in Airflow's
    own environment (they live in a separate virtualenv).
    """
    spec = importlib.util.spec_from_file_location("news_feeds", f"{NEWS_SRC}/ingest/feeds.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses need the module registered
    spec.loader.exec_module(module)
    return sorted({feed.source for feed in module.FEEDS})


@dag(
    dag_id="news_ingest",
    schedule="*/10 * * * *",
    start_date=datetime(2026, 12, 1),
    catchup=False,  # don't backfill every 10-min slot since start_date
    max_active_runs=1,  # never let a slow run overlap the next one
    dagrun_timeout=timedelta(minutes=9),
    default_args={
        "retries": 2,
        "retry_delay": timedelta(seconds=30),
        "retry_exponential_backoff": True,  # 30s, then ~60s
        "execution_timeout": timedelta(minutes=3),  # kill a hung task
    },
    tags=["news", "ingest"],
    doc_md=__doc__,
)
def news_ingest():
    @task.bash(map_index_template="{{ news_source }}")
    def ingest_source(source: str) -> str:
        # Show "yonhap", "donga", ... in the UI instead of map index 0, 1, ...
        get_current_context()["news_source"] = source
        return f"{NEWS_INGEST} --source {shlex.quote(source)}"

    ingest_source.expand(source=_load_sources())


news_ingest()
