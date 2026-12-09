# Skill Exchange Platform: database setup

MySQL SQL for BBF302E Milestone 2's 12-table model, plus a Flask demo with protected direct messaging routes. Docker runs MySQL and Flask locally. There is no ORM, stored procedure, trigger, or user-defined SQL function.

## Requirements and scope

Docker runs MySQL 8.4 with InnoDB. For a native setup, use MySQL 8.0.16 or later; earlier versions do not enforce CHECK constraints. The Flask demo uses the proposal's mysql-connector driver directly.

This package covers schema creation, initial data, public Flask queries, and protected direct messaging. Full application features, login, and exchange-request routes are still pending. The SQL CRUD examples are drafts for each assigned member to review and explain; their presence does not prove individual authorship.

## Run with Docker

A local `.env` file has been created with a generated development database password. It is ignored by Git. For another checkout, copy `.env.example` to `.env` and replace its placeholder with a local password.

```sh
docker compose up -d --build
docker compose ps
```

Open http://127.0.0.1:5001/ for the skill catalog, `/health` for a raw SQL database check, and `/api/skills?q=Python` for a parameterized search query. Conversation and message endpoints require a bearer token. This is a local Flask development server with debug disabled.

Docker maps MySQL to localhost port 3307 and Flask to localhost port 5001. Tables and sample rows load automatically on the first startup of the new named MySQL volume. Docker creates the database, so do not also run `00_create_database.sql` on that initialized database. The named volume preserves records after containers stop; editing seed files will not reload an existing volume.

```sh
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u"$MYSQL_USER" "$MYSQL_DATABASE"' < sql/03_verify.sql
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u"$MYSQL_USER" "$MYSQL_DATABASE"' < sql/crud/rafi.sql
docker compose stop
```

The public Flask demo has three GET routes. The protected conversation and message routes in `messaging.py` use raw SQL, one database transaction per request, and bearer JWT verification in `auth.py`. Set a long random `JWT_SECRET` in your local `.env` before starting Flask. A login route is not yet provided; the accounts owner can call `issue_token()` after checking credentials. Exchange-request routes are still pending. Search uses bound parameters, and private profile fields are not returned.

## Create the database without Docker

Run these commands from this folder, replacing YOUR_MYSQL_USER with your existing MySQL username. The `-p` option prompts for the password; do not commit credentials.

```sh
mysql --default-character-set=utf8mb4 -u YOUR_MYSQL_USER -p < sql/00_create_database.sql
mysql --default-character-set=utf8mb4 -u YOUR_MYSQL_USER -p skills_exchange < sql/01_schema.sql
mysql --default-character-set=utf8mb4 -u YOUR_MYSQL_USER -p skills_exchange < sql/02_seed.sql
mysql --default-character-set=utf8mb4 -u YOUR_MYSQL_USER -p skills_exchange < sql/03_verify.sql
```

The schema and seed entry points use the mysql client's SOURCE command. Run them from the project root so relative paths resolve. In MySQL Workbench, execute `00_create_database.sql`, select `skills_exchange` as the default schema, then execute `schema_complete.sql`, `seed_complete.sql`, and `03_verify.sql` instead. The complete files contain exactly the same table definitions and inserts; use either path once, not both.

Scripts deliberately contain no DROP, TRUNCATE, disabled foreign keys, or INSERT IGNORE. They are initial setup files, not repeatable migrations. If the database or tables already exist, stop and inspect them instead of deleting data. Do not use mysql's `--force` option. MySQL DDL commits automatically: a failed schema import can leave earlier tables created. Use a new empty database for a clean retry. Seed rows use a transaction, but an SQL editor must stop and ROLLBACK on any error before COMMIT.

## Dataset

There are 50 fictional users and 2,466 total rows. The sample size is 50 users plus related records, as requested. The fixed dataset was generated with seed 302; the SQL and CSV files contain the resulting records. CSVs are inspection copies; SQL files are the import source. Empty CSV fields mean SQL NULL. User records use reserved example.com email addresses, fictional names, and no real phone numbers.

| Table | Rows |
|---|---:|
| User | 50 |
| AuthToken | 35 |
| UserProfile | 50 |
| Skill | 15 |
| UserSkill | 160 |
| Conversation | 110 |
| Message | 1,500 |
| ExchangeRequest | 180 |
| ExchangeConsent | 120 |
| Review | 180 |
| Report | 60 |
| SystemSetting | 6 |

The 50 accounts include two admins and 48 regular users. Status counts are 46 ACTIVE, two PENDING, one BANNED, and one DELETED. All have profile rows; the deleted profile has its personal fields cleared. Listings include OFFER and LEARN. Conversations have unique ordered pairs. The dataset includes read/unread messages, multiple request states, reviews of completed requests, mutual/withdrawn consents, and handled/unhandled reports. Timestamps describe October-November 2026 scenarios; token expiry is relative to those dates.

All accounts share the demo-only password `SkillsDemo2026!`, stored as a bcrypt hash. This is fictional development data. Real registration must generate a fresh random bcrypt salt per password. AuthToken contains only simulated SHA-256 hashes; no usable verification links are included.

## Schema constraints

Every planned column is present with the planned type, nullability, primary key, and foreign keys. UserProfile uses user_id as its shared primary/foreign key and ON DELETE CASCADE. Other foreign keys use ON DELETE RESTRICT. Composite uniqueness protects user-skill listings, conversation pairs, and reviews per participant/exchange; ExchangeConsent has a composite primary key. The planned query indexes are included.

CHECK constraints cover ratings, different participants, ordered conversation pairs, boolean values, token email requirements, timestamp order, completed-exchange timestamps, and deleted-account timestamps. SystemSetting has six initial approved keys: rating_weight, exchange_weight, skill_match_weight, activity_weight, search_limit, and recommendation_limit. The milestone does not define exact key names: these six are implementation choices. Weights must be between 0 and 1; limits must be whole numbers between 1 and 100.

Cross-table business rules remain application responsibilities, as allowed by Milestone 2. The sample data respects them, and `03_verify.sql` checks them: conversation membership, ownership of OFFER listings, review eligibility, consent eligibility, and administrator roles. Plain CHECK constraints cannot inspect other tables. No triggers or stored functions enforce these rules here. Future raw SQL application transactions must also authorize the acting user, enforce request transitions, prevent edits that invalidate historical records, handle soft deletion and token expiry, and protect private contact information.

## Member SQL examples

`sql/crud/` has one file per member covering all their assigned tables. Each includes SELECT and at least one INSERT, UPDATE, or DELETE; examples run inside a transaction ending in ROLLBACK so the initial data stays intact. A READ is itself a CRUD operation. These are milestone examples, not the complete final application's CRUD coverage or authenticated endpoints.

```sh
mysql -u YOUR_MYSQL_USER -p skills_exchange < sql/crud/rafi.sql
```

Use the corresponding file for each member. Review the SQL before running it and stop on errors.

## Verification status

Offline checks passed for counts, primary and composite unique keys, all foreign-key references, enum values, timestamp order, and dataset cross-table business rules. Split and complete SQL versions match. See `VALIDATION.txt` for the final live MySQL and Flask checks.

See `GITHUB_PUSH_PLAN.md` for each person's branch and push sequence. Nothing has been committed or pushed.

## Recreate the sample files

`scripts/generate_data.py` contains the original dataset-generation logic, with its export step adjusted to the project's split SQL layout. Run from this directory:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-data.txt
.venv/bin/python scripts/generate_data.py
```

This recreates the CSVs, manifest, individual seed SQL files and `sql/seed_complete.sql` for 50 users using seed 302. It does not connect to or modify the running database. Existing generated files are overwritten. The pinned generator dependencies reproduce the delivered sample files byte for byte; this was tested in a separate temporary folder.
