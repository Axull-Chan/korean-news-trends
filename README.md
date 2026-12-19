# Korean News Trend Tracker

Collects Korean news headlines from 15 outlets' public RSS feeds every 10 minutes, extracts the
nouns from each headline and summary, and shows which topics are spiking right now
compared with their usual level.

Built as a small but complete data pipeline: **Airflow** schedules the fetching, **Kafka**
buffers raw items, an always-on **consumer** cleans them and extracts keywords,
**Postgres** stores everything, and a web UI (plain HTML/JS over a small **FastAPI** JSON
API) shows the news stories and trending keywords.
Everything runs locally with one `docker compose up`.

```mermaid
flowchart LR
    rss[(RSS feeds<br/>15 outlets)] --> af["Airflow<br/>every 10 min<br/>one task per source"]
    af -- raw items --> k[["Kafka<br/>news.raw<br/>kept 24 h"]]
    k --> c["consumer<br/>clean · dedupe · keywords"]
    c --> pg[(Postgres)]
    c -. unprocessable .-> dlq[["Kafka<br/>news.raw.dlq<br/>kept 7 days"]]
    pg --> api["JSON API<br/>(FastAPI)"] --> ui["Web UI<br/>HTML · JS · CSS"]
```

## Quick start

Needs Docker (Docker Desktop on Mac/Windows), `make` and `python3` (both preinstalled on
macOS and most Linux; `make init` uses Python only to generate the passwords).

```bash
make init                 # creates .env with random passwords
docker compose up -d      # builds and starts everything
```

- News UI: http://localhost:8000 (stories, trends, search)
- Airflow: http://localhost:8080 (user `admin`, password = `AIRFLOW_ADMIN_PASSWORD` in `.env`)

The first build takes several minutes (it downloads ~3 GB of base images and libraries). Airflow starts fetching on the next 10-minute mark
(…:00, …:10, …); the news UI shows data a minute after that. To fetch immediately:
`docker compose run --rm ingest`.

All ports listen on 127.0.0.1 only, so nothing is reachable from other devices on your network.

**Resources** (measured): about **2.8 GB of memory** in Docker (Airflow 0.95 GB; Kafka 0.6 GB;
the consumer and the web UI about 0.55 GB each, mostly the Korean language model that each
loads; Postgres 0.1 GB). Give Docker at least 3.5 GB. Disk: about **3.8 GB** of images, plus up to 5 GB of build cache that
`docker builder prune` can reclaim. The data itself is small: the first day held ~1,650 articles, about 4 MB with keywords and indexes.

| Service       | What it does                                                            |
|---------------|-------------------------------------------------------------------------|
| `postgres`    | Articles, keywords, pipeline status, and Airflow's own database         |
| `airflow-*`   | API server + UI, scheduler (runs the tasks), DAG processor              |
| `kafka`       | Single broker; holds raw feed items so nothing is lost if Postgres is down |
| `kafka-init`  | Creates the topics, then exits (safe to run on every start)             |
| `consumer`    | Reads Kafka, cleans, dedupes, extracts keywords, writes to Postgres     |
| `web`         | News UI + JSON API (FastAPI, `src/web`)                                  |
| `ingest`      | Manual one-off fetch (`docker compose run --rm ingest`)                 |

## How it works

**Fetching (Airflow).** The `news_ingest` DAG runs every 10 minutes with one task per news
source. A broken feed only fails its own task, which retries twice (30 s, then ~60 s) and is
killed after 3 minutes; the other sources are unaffected. Runs never overlap and missed runs
are not backfilled. Each task runs `news-ingest --source <name>`, which downloads the feeds
and publishes every item to Kafka. It fails (so Airflow retries) if Kafka does not confirm
every message.

**Sources** (`src/ingest/feeds.py`, read by the DAG, so adding a feed there adds a task):
연합뉴스, 연합뉴스TV, 뉴시스 (wire services), 조선일보, 동아일보, 경향신문, 한겨레, 서울신문,
국민일보, 세계일보, 매일경제, 한국경제, SBS, 노컷뉴스 (CBS), and Google News' Korean top
stories. 뉴시스 is the largest (~600 articles a day, ~40% of the total), so "most mentioned"
leans towards wire copy; stories count outlets, not articles, so they don't. KBS, YTN,
중앙일보, 한국일보 and 뉴스1 publish no feed we could find; MBC's lists only radio bulletins
and JTBC's is stale. Some feeds need care with dates: 노컷뉴스 writes Korean time labelled
GMT (corrected per feed), 세계일보's dates need a lenient parser, and 국민일보 dates next-day
print articles a day ahead. Any date in the future is replaced by the fetch time. 국민일보 also escapes its summary markup (sometimes twice),
so the cleaner strips tags again after decoding entities.

A new source's first fetch brings its recent backlog all at once, so for a few hours
stories gain outlets faster than real news would, and big-story alerts can fire in a burst.

**Messages (Kafka).** One JSON message per raw feed item, keyed by source, with a
`schema_version` so the format can change later. `news.raw` has 6 partitions and keeps 24 hours
(max ~512 MB). Messages the consumer cannot process go to `news.raw.dlq` with the error in
the message headers, kept 7 days.

**Processing (consumer).** Reads up to 200 messages or 2 seconds' worth, then:
strips HTML and bylines, normalises URLs (drops tracking parameters), drops photo-only posts,
removes duplicates (same URL, or the same long summary from the same source, also against
articles stored earlier), and extracts nouns with [kiwipiepy](https://github.com/bab2min/kiwipiepy)
(pure Python, no Java), minus a stopword list (`src/process/stopwords.txt`). Nouns written
together without a space are kept as one compound (개인정보, not 개인 + 정보; 정상회담,
헌법재판소), with names inside a compound also kept on their own (트럼프 in 트럼프정부). Endings that make a new noun
are kept (영유권, 대학생, 지지율), others dropped (학생들 → 학생). Names the analyser doesn't
know (마러라고) and second names counted as one keyword (토허구역 → 토지거래허가구역,
인공지능 → AI) are listed at the top of `src/process/keywords.py`; search understands both forms.
It writes to Postgres and only then marks the messages as read in Kafka.

**Web UI** (http://localhost:8000). **Stories** shows each news event as a card: the most
typical headline, a coverage bar with one segment per outlet (width = its articles), the
time span, and two other outlets' headlines. Its title opens the **story page**: a timeline
with one lane per outlet (one dot per article; the first report is ringed), when the first
outlet reported it and how long the others took, every headline grouped by outlet, and
**related stories** from the last 7 days.
Beside it, **rising keywords** with a growth badge (×N = N times the usual level, "new" when
the usual level is 0) and a sparkline. **Trends** shows all rising and most-mentioned
keywords, with the overview numbers (articles stored, last fetch) and the trend settings
(minimum mentions, smoothing; see below). **Search** shows one keyword per hour over the
last 24 h, 7 d or 30 d and its articles, with suggestions as you type. The 1h / 24h / 7d
switch applies to every page; it and the settings are remembered in the browser. Pages
refresh every minute.

Front end: `src/web/static` (`index.html`, `app.js`, `style.css`): no framework, no build
step, nothing loaded from the internet, and feed text is always inserted as text, never as
HTML. API: `src/web/api.py`, documented at http://localhost:8000/api/docs; results are
cached for 60 s (health for 15 s).

**Pipeline status.** The coloured dot in the top bar opens the status panel: messages
waiting in Kafka, the last batch time, totals since the consumer started, the DLQ size,
the last backup and the quietest outlets. It turns red if the consumer has been silent for
2 minutes, or if nothing was fetched for 25 minutes (Airflow stopped).
It also turns yellow when a source stops producing new articles for much longer than its
usual rate explains (silence long enough to expect ≥ 6 articles), e.g. a feed stuck on the
publisher's side while every Airflow task stays green.

**When the computer sleeps**, everything pauses. The web service notices the jump in time
(`src/web/awake.py`) and only counts silence from the moment it woke up: the status shows
"Catching up" until the next fetch, and a consumer or Airflow that stays silent afterwards
still turns it red. Outlets are only blamed for silence during time that was collected, and not for 00:00-06:00 KST, when little is published. A
fetch also recovers roughly the 90 minutes before it, because feeds list recent items, so
hourly wake-ups lose little; **articles from longer sleeps are lost** (`src/process/coverage.py`).

**Alerts (macOS).** `make alerts-install` checks the pipeline every minute, also after
login, and posts a notification when:

- the status turns yellow or red (the same rules as the dot), then a reminder every 6 h
  while it stays that way, and once more when it is healthy again;
- the news API can't be reached (Docker not running);
- a **big story** breaks: 7+ of the 15 outlets within 6 h of the first report (about 1–2 a
  day).

Big stories between midnight and 07:00 KST are held and sent as one summary at 07:00 (or at
the first fetch after the computer wakes up later). Pipeline problems are sent at any hour.
To change the hours, edit `QUIET_UNTIL` in `src/alerts/check.py`.

A status must hold for two checks in a row, so a brief blip (the consumer catching up
after a batch) doesn't alert. The checker (`src/alerts/check.py`) is a small
standard-library script run by launchd; it reads the same JSON API as the web UI and keeps
its state and log in `.alerts/`. `make alerts-test` sends a test notification,
`make alerts-log` lists what was sent, and `make alerts-uninstall` stops it. If nothing
appears, allow notifications for **Script Editor** in System Settings → Notifications
(macOS shows them under that name).

### Trend score

```
score = (articles in current window + smoothing) / (average of previous N windows + smoothing)
```

1.0 means a keyword is at its usual level; 3.0 means three times usual. Smoothing keeps a word
that goes from 0 to 1 mention from looking infinitely "hot", and a minimum count hides noise.
Windows: 1h vs. previous 24h, 24h vs. previous 7 days, 7d vs. previous 4 weeks. Until enough
history exists, the news UI says so: baselines are near 0 and the score mostly follows the count.

Earlier windows of which less than a quarter was collected (the computer slept) are left
out of the average, and the rest is scaled to the collected time, so a night asleep doesn't
make everything look like it is rising. If no window qualifies, all are averaged as they are.

### Stories

One event is reported by many outlets under different wordings, and its keywords are spread
over several rows of the keyword lists. The Stories tab groups the articles instead
(`src/process/stories.py`):

1. Keywords are taken from **headlines only**. Headlines name the event; summaries add
   filler words, and daily roundups mention every topic at once.
2. Two articles are linked when their headlines share **at least two uncommon words**
   (평택 + 창고). One shared word is not enough: 돌파 alone would join a film's box office
   with parental-leave statistics. Rarer words count more, and words in over 6% of the
   window's headlines don't link anything.
3. Each linked group of more than 6 articles is split into separate events with community
   detection (Louvain, networkx), so one article that mentions two events doesn't merge them.
   A group with very few direct links (a chain of events) is split once more.
4. A story needs 3+ articles from 2+ outlets. Its headline is the article with the most of
   the story's keywords.

The thresholds were picked by reading every headline of the top stories on real data: on
2026-12-17, the top 15 stories of the last 24 h held 105 articles, of which 3 did not belong.
Grouping takes ~0.05 s; keyword extraction of the headlines up to ~1 s (cached 60 s).

Stories have no stored id: they are regrouped from the headlines on every refresh, so a
story page is addressed by one of its articles (`#/story?id=…`) and finds whichever story
holds that article now. **Related stories** are the other stories of the last 7 days that
share **at least two** story keywords, rarest shared words first; the page shows the shared
words. One shared word is not enough: 탄핵 alone linked the 조희대 stories with a Philippine
vice-president's impeachment, and 남성 linked a protest death with an exam-cheating case.

## Design decisions

- **One Airflow task per source**, not one task for all: failures, retries and run times are
  visible per source in the UI, and one slow site cannot hold up the rest.
- **Kafka between fetching and processing**: fetch tasks stay short (keyword extraction is the
  slow part); Postgres downtime does not lose news; and the last 24 h of raw items can be
  reprocessed after improving the cleaner or stopwords, without refetching.
- **At-least-once delivery with idempotent writes**: offsets are committed only after Postgres
  commits. A message delivered twice is harmless because `articles.url` is unique. Simpler and
  more robust than exactly-once transactions.
- **A dead-letter topic** so one bad message cannot block everything behind it.
- **Our code in its own virtualenv inside the Airflow image**: Airflow and the app pin different
  versions of shared libraries; separate environments mean neither can break the other.
  The Airflow image is the "slim" one plus only the `postgres` and `fab` extras (1.9 GB vs. 3.9 GB).
- **Headlines and summaries only**, from public RSS feeds: no full-text scraping. Links point to
  the publishers' own sites.

## Operations

```bash
make logs          # follow all logs
make dlq           # show messages the consumer rejected, with their errors
make counts        # articles per source
make top           # top 20 keywords of all time
make psql          # SQL shell
make backup        # back up both databases to ./backups now
make restore-check # prove the newest backup restores (throwaway database)
make rebuild-keywords  # recompute stored keywords after editing stopwords or the cleaner
docker compose down              # stop everything, keep all data
docker compose down -v           # stop and DELETE all data (articles, Kafka, Airflow history)
```

**Backups.** The `news_backup` DAG runs every night at 03:00 KST (18:00 UTC). It dumps the
news database and Airflow's database to `./backups/` on your computer, outside Docker, so
the files survive `docker compose down -v` and Docker Desktop resets. It keeps the newest 7
of each, and after every backup restores the news dump into a throwaway database and checks
the row counts. Each news dump is about 0.5 MB today and grows with the data. The Pipeline health panel shows the last backup
time and turns yellow if it is more than 26 h old.

To restore the news data (e.g. after the data volume was deleted), with the stack running:

```bash
docker compose stop consumer airflow-scheduler          # nothing writes while restoring
docker compose exec -T postgres sh -c \
  'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' \
  < backups/news_YYYYMMDDTHHMMSSZ.dump                   # pick a file from ./backups
docker compose start consumer airflow-scheduler
```

`--clean` replaces the current tables with the backup's, so anything stored after the
backup is lost (Kafka still holds the last 24 h of raw items; see "Reprocess" below).

**After editing stopwords** (`src/process/stopwords.txt`) or the word lists in `keywords.py`: `docker compose build` and
`docker compose up -d` so the consumer uses the new list, then `make rebuild-keywords`
to recompute keywords for every stored article from its title and summary (no refetch).

**Reprocess the last 24 h of raw items** (e.g. after changing the cleaner): stored articles are
skipped by URL, so first delete what you want rebuilt, then rewind the consumer:

```bash
docker compose stop consumer
docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 \
  --group news-consumer --topic news.raw --reset-offsets --to-datetime 2026-12-17T00:00:00.000 --execute
docker compose start consumer
```

**Troubleshooting**

- *Port already in use*: change `POSTGRES_PORT`, `WEB_PORT`, `AIRFLOW_PORT` or
  `KAFKA_PORT` in `.env`.
- *Services restarting or very slow*: Docker probably has too little memory (needs ~3.5 GB).
- *Disk full*: `docker builder prune` removes build cache. Don't use Docker Desktop's
  "Clean / Purge data": it also deletes the data volumes.
- *Kafka volume looks big (1 GB+) in Docker Desktop*: Kafka preallocates sparse index files;
  real use is a few MB. New installs create only one internal offsets partition, which avoids this.
- *Pipeline health is red*: `docker compose logs consumer`. The consumer retries Postgres
  forever, so it usually recovers by itself once Postgres is back.

## Failure drills (tested 2026-12-17)

| Drill | Result |
|---|---|
| One feed's host blocked | Its task failed after 3 attempts; the other 9 sources succeeded in the same run (drill run with 10 sources) |
| Postgres stopped for 5 min | 884 messages waited in Kafka; all processed ~20 s after Postgres returned, nothing lost |
| Consumer stopped, then started | Stopped cleanly in 2 s; the backlog drained in ~30 s |
| Malformed / unknown-version messages | Both landed in the DLQ with their errors; good messages kept flowing |

`make integration` repeats the core of this automatically: it publishes test items (twice, to
check duplicates are skipped) plus a malformed one to throwaway topics, runs the real consumer
against the real Postgres, checks the results and the DLQ, and cleans up after itself.

## Development

Needs Python 3.11/3.12 and [uv](https://docs.astral.sh/uv/).

```bash
make setup          # install deps into .venv
make test lint      # unit tests (no Docker needed) and linter
make integration    # end-to-end test (needs the stack running)
make db             # start only Postgres
make ingest-direct  # fetch and write straight to Postgres, no Kafka
make ingest         # fetch and publish to Kafka (stack running)
make consume        # run the consumer on your machine (stop the container first)
make web            # news UI + API on your machine (http://localhost:8000)
```

GitHub runs the linter, the unit tests and the end-to-end test (with its own throwaway
Kafka and Postgres) on every push and pull request: `.github/workflows/tests.yml`,
results in the repository's Actions tab.

Code: `src/ingest` (feeds, fetching, CLI), `src/stream` (Kafka messages, producer, consumer),
`src/process` (cleaning, keywords, trend score), `src/db` (schema, writes, read queries),
`src/web` (JSON API, front end, pipeline health rules), `src/alerts` (macOS notifications), `dags/news_ingest.py`, schema in `sql/001_schema.sql`.

## Limitations

- **Airflow and the app share one Postgres server.** When it is down, the scheduler also stops
  (and restarts itself afterwards), so no fetching happens during the outage. A separate
  database server would avoid this at the cost of ~100 MB more memory.
- **Single Kafka broker, one copy of each message**: fine on one machine, not fault-tolerant.
- **Compounds split a broad topic**: 탄핵 articles are spread over 탄핵, 탄핵소추, 탄핵심판
  and 탄핵소추안 rather than counted under one word. Summaries that lack spaces can glue
  unrelated nouns together (rare, so they never reach the trend lists). Stopwords are a
  hand-made list, and new slang may be missed.
- **Stories are approximate**: a few articles join the wrong story through a common pair of
  words, two closely related reports can merge (반도체 호황 and 건설업 매출 감소, from the
  same statistics release), and a long-running topic appears as several stories, one per
  development (헌재 평의, 대리인단, 전체판사회의 ...), not one "탄핵" story; the story page's
  related stories link them. Two words shared by chance still link unrelated stories now and
  then (대통령 + 총리: summits with two different prime ministers).
- **Backups stay on this computer.** They protect against Docker mishaps, not against losing
  the Mac; Time Machine or copying `./backups` elsewhere covers that.
- **RSS gives only recent items**: there is no history from before the first run.
- **The stale-feed warning is coarse**: it uses each source's average rate over up to 7 days,
  not time of day beyond leaving out 00:00-06:00 KST, so slow sources can still trigger it in
  the late evening, and a short stall
  (under ~1.5–5 h depending on the source) goes unnoticed.
