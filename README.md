# Skill Exchange Platform — Milestone 3

Python Flask, MySQL 8.4/InnoDB and raw parameterized SQL. The project keeps the 12-table Milestone 2 schema. No SQLite or ORM is used. Core routes cover login, profiles, listings, search/recommendations, messages, exchanges, mutual consent, reviews and moderation. See API_REFERENCE.md for current coverage and remaining M4 work.

## Start the local demo

Use the existing local `.env`. In a fresh checkout, copy `.env.example` to `.env` and replace its password and JWT secret placeholders with local values. Never commit credentials.

```sh
docker compose up -d --build
docker compose ps
```

Open http://127.0.0.1:5001/. Demo accounts are `demo1`, `demo2`, `demo3`; admins are `admin1`, `admin2`. Their development-only password is `SkillsDemo2026!`. This password is for the synthetic sample only.

MySQL is exposed on localhost port 3307; Flask is on port 5001. Containers connect using MySQL's internal port 3306. Debug mode is off. The new `team_demo_data` volume initializes from Nigar's small seed; the previous `mysql_data` volume is retained unchanged. SQL initialization runs only on a new empty volume. Editing seed files does not reload an existing database. Never delete a volume just to resolve a Git change.

## Project files

- `app.py`: login, profiles, listings, discovery, consent, reviews and admin routes.
- `auth.py`: the team's shared JWT creation/verification and ACTIVE-account checks.
- `messaging.py`: Anthony's conversation, message and exchange blueprint, with small integration additions for inbox previews and sender activity.
- `db.py`: the team's direct MySQL connection and query helpers; one transaction per request.
- `queries.py`: shared read SQL for discovery and benchmarks.
- `templates/index.html`: Jinja catalog, public search, login and JSON request demo.
- `scripts/generate_data.py` and `scripts/templates.py`: Nigar's generator and content templates, kept unchanged from GitHub.
- `scripts/performance.py`: loads her named scales into the isolated performance database and measures SQL/HTTP timings.
- `scripts/plot_performance.py`: plots measured CSV results.
- `tests/test_workflow.py`: real-MySQL API integration checks with temporary-record cleanup.
- `sql/`: the schema, seeds, member SQL examples and verification queries.

## Generate data using Nigar's script

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-data.txt
.venv/bin/python scripts/generate_data.py --scale small
```

The small scale writes `data/*.csv`, `data/manifest.json`, `sql/seed/*.sql` and `sql/seed_complete.sql`. It has 50 users and 2,466 total rows; the account distribution is 43 ACTIVE, three PENDING, two BANNED and two DELETED. Names, profile/contact fields and conversation text are synthetic. The default fixed dataset end is 7 December 2026 at 08:00, with seed 302.

To generate the larger SQL file without touching the database or small seed:

```sh
.venv/bin/python scripts/generate_data.py --scale xlarge
```

This writes `generated/seed_xlarge.sql`; generated/ is ignored by Git. With no --scale argument, her script generates both small and xlarge, so use an explicit scale when you only need the demo. Her --load option inserts into an existing empty MySQL schema; use environment variables for credentials rather than putting passwords in command history. See PERFORMANCE.md for the safer isolated benchmark workflow.

## Verify and demonstrate

```sh
docker compose exec -T flask python tests/test_workflow.py
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql --table -u"$MYSQL_USER" "$MYSQL_DATABASE"' < sql/03_verify.sql
```

The integration suite uses temporary users and removes their records afterwards. The verification SQL includes dataset-snapshot checks evaluated against the generator's fixed --now timestamp; those historical snapshot expectations need interpretation after genuine application activity changes the records. They are not all permanent SQL constraints.

Each file under sql/crud/ contains a member's standalone SQL examples. Run one with the same MySQL command and its file path. Transactions end in ROLLBACK so examples preserve the seed.

## Native database setup

For an existing MySQL server, run these from the repository root, replacing YOUR_MYSQL_USER:

```sh
mysql -u YOUR_MYSQL_USER -p < sql/00_create_database.sql
mysql -u YOUR_MYSQL_USER -p skills_exchange < sql/01_schema.sql
mysql -u YOUR_MYSQL_USER -p skills_exchange < sql/02_seed.sql
```

Use an empty schema. The entry points use mysql-client SOURCE commands; in an SQL editor, use schema_complete.sql and seed_complete.sql instead. Do not execute both forms or use --force to ignore errors. There are no destructive resets in the demo import scripts; MySQL DDL commits automatically.

See VALIDATION.txt for current results, PERFORMANCE.md for the scaling experiment, and GENERATOR_INTEGRATION.md for provenance, backups and compatibility changes. No Git commits or pushes were made by this integration.
