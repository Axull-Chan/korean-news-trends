"""Nightly backup of the news and Airflow databases to ./backups on your computer.

Runs at 18:00 UTC (03:00 KST, when little news is published). Keeps the newest 7 of each.
Restore instructions are in the README ("Backups").
"""

from datetime import datetime, timedelta

from airflow.sdk import dag, task


@dag(
    dag_id="news_backup",
    schedule="0 18 * * *",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 2,
        "retry_delay": timedelta(minutes=5),
        "execution_timeout": timedelta(minutes=20),
    },
    tags=["backup"],
    doc_md=__doc__,
)
def news_backup():
    # The trailing space matters: a bash_command ending in ".sh" is treated by Airflow as
    # the name of a template file to load, which fails with TemplateNotFound.
    @task.bash
    def dump_databases() -> str:
        return "bash /opt/news/scripts/backup.sh "

    @task.bash
    def check_restore() -> str:
        return "bash /opt/news/scripts/restore_check.sh "

    dump_databases() >> check_restore()


news_backup()
