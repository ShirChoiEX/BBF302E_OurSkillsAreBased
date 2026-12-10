# Performance measurements using Nigar's generator

`scripts/generate_data.py` and `scripts/templates.py` are Nigar's versions from the team's GitHub repository. They are the single source of synthetic records. `scripts/performance.py` imports her `generate()` and `load_mysql()` functions; it does not implement another generator.

Assigned responsibilities remain Nigar for data generation and Rafi for performance measurement. Authorship is determined by the real Git history, not these labels.

## Dataset sizes

| Scale | Users | Listings | Conversations | Messages | Requests | Catalog skills |
|---|---:|---:|---:|---:|---:|---:|
| small | 50 | 160 | 110 | 1,500 | 180 | 15 |
| medium | 1,000 | 4,000 | 1,000 | 10,000 | 800 | 100 |
| large | 5,000 | 20,000 | 10,000 | 100,000 | 8,000 | 200 |
| xlarge | 10,000 | 40,000 | 50,000 | 1,000,000 | 30,000 | 200 |

These are the sizes defined by her SCALES dictionary. Unlike the older benchmark, tables do not all grow proportionally. The generator includes multiple locales, realistic message templates, varied account/request states and unequal user activity. Default seed: 302. Default dataset end: 2026-12-07 08:00:00.

## Run

```sh
docker compose up -d --build
docker compose --profile performance up -d mysql-performance flask-performance
docker compose exec -T -e DB_HOST=mysql-performance -e DB_NAME=skills_performance flask python scripts/performance.py --scales small medium large xlarge --repeats 10 --workers 4 --reset-performance-database
```

Only the disposable `skills_performance` database is replaced. The loader refuses another database name. It recreates the unchanged schema, loads Nigar's generated rows in her TABLE_ORDER, and runs her consistency queries before benchmarks update account activity. The app demo remains a separate 50-user database.

The harness looks up the ACTIVE `demo1` account, the active Python catalog skill (kept constant at every size) and one of its conversations. It does not assume a fixed user or chat ID across scales, and checks that the common search skill exists. The selected inputs and actual row counts are saved in dataset_sizes.json.

## Measurement

Query definitions come from queries.py, shared with Flask. SQL timing covers execute plus fetchall, excluding connection setup. HTTP timing covers the complete Flask response including authentication lookup, connection, queries and JSON; login is excluded. Three warm-ups precede ten measured sequential requests and forty requests at four workers. Median and nearest-rank p95 are reported. Targets are 200 ms for standard operations and 2,000 ms for search/recommendation.

These are exploratory, warm-cache, single-machine measurements. Named scales vary more than one table and include different distributions, so the graph is a dataset-scaling comparison, not an isolated message-count experiment. Ten sequential observations are a limited tail sample. This does not establish every endpoint's latency or production capacity.

Current results: evidence/performance/query_times.csv, dataset_sizes.json, environment.json and scaling_graph.png. Earlier results and reports made with the previous generator are archived under evidence/archive/2026-12-09-original-generator/; they must not be presented as results of Nigar's generator or used for a direct speedup claim.

To plot, use a Python environment with the optional plotting dependencies:

```sh
python -m pip install -r requirements-performance.txt
python scripts/plot_performance.py evidence/performance
```

Caching, HDFS, Spark, sharding and multiple database machines are not implemented. Evaluate measured bottlenecks and query plans before adding infrastructure. Stop optional services after measurements:

```sh
docker compose --profile performance stop flask-performance mysql-performance
```
