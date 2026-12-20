# Swapademy: Skill Exchange Platform

Python Flask, MySQL 8.4/InnoDB and raw parameterized SQL. The project keeps the 12-table Milestone 2 schema; ExchangeRequest stores only the two listings, not the requester, recipient or conversation ids (BCNF), and the `ExchangeRequestUsers` view derives them from the listings for reading. No SQLite or ORM is used. Core routes cover login, profiles, listings, search/recommendations, messages, exchanges, mutual consent, reviews and moderation. See API_REFERENCE.md for current coverage and remaining M4 work.

## Start the local demo

Use the existing local `.env`. In a fresh checkout, copy `.env.example` to `.env` and replace its password and JWT secret placeholders with local values. Never commit credentials.

```sh
docker compose up -d --build
docker compose ps
```

Open http://127.0.0.1:5001/. Demo accounts are `demo1`, `demo2`, `demo3`; admins are `admin1`, `admin2`. Their development-only password is `SkillsDemo2026!`. This password is for the synthetic sample only.

## Email links

- The site sends an email when you register, reset your password or change your email.
- The emails go to Mailpit, a test inbox that starts with the site.
- Open http://localhost:8025 to read the emails and click the links.
- Open the links on the same computer that runs the site.
- No email account is needed.
- Links are never shown on the page, so nobody can reset another person's password.
- Without Docker and without `MAIL_SERVER`, the links are written to the Flask log.

## Web pages

Sign in at http://127.0.0.1:5001/login. Pages: `/register`, `/login`, `/forgot`, `/account` (password, login email, delete account), `/me` and `/users/<id>` (public profile with paginated reviews), `/profile/edit`, `/reviews`, `/reports`, `/contacts` (mutual contact sharing), `/messages` (inbox, chats, message search), `/listings/<id>/message` (start a chat from a skill offer; link it next to OFFER listings) and `/exchanges` (exchange requests) and, for admins, `/admin/tokens` (email link audit and cleanup), `/admin` (dashboard), `/admin/reports` and `/admin/settings`. Members see their popularity rank at `/ranking`. Web pages keep the same JWT in an HttpOnly cookie; the JSON API still accepts `Authorization: Bearer`.

MySQL is exposed on localhost port 3307; Flask is on port 5001. Containers connect using MySQL's internal port 3306. Debug mode is off. The new `team_demo_data` volume initializes from Nigar's small seed; the previous `mysql_data` volume is retained unchanged. SQL initialization runs only on a new empty volume. Editing seed files does not reload an existing database. Never delete a volume just to resolve a Git change.

## Database backups

While the stack is running, the `backup` service saves a compressed copy of the database to `backups/` every day and keeps the newest 14 (change this with `BACKUP_KEEP` in `.env`). The files contain personal data and password hashes: Git ignores them, and they should not be shared. They are on the same computer as the database, so copy them elsewhere to survive a disk failure.

```sh
docker compose exec backup bash /backup.sh now
docker compose exec backup bash /backup.sh list
docker compose stop flask
docker compose exec backup bash /backup.sh restore FILE_NAME_FROM_LIST
docker compose start flask
```

Restoring replaces the current data. The script first checks that the file is complete and saves the current data as `before-restore_*.sql.gz`.

## Project files

- `app.py`: login, profiles, listings, discovery, consent, reviews and admin routes.
- `auth.py`: the team's shared JWT creation/verification, ACTIVE-account checks, cookie sessions and server-side logout revocation.
- `accounts.py` and `mailer.py`: Nigar's registration, email confirmation, login/logout, password reset/change, email change, contact sharing and email link audit pages; SMTP delivery.
- `admin.py`, `templates/admin/` and `scripts/backup.sh`: Sarvar's own ranking, settings, report moderation, bans, statistics and database backups.
- `profiles.py`: Emina's public profile, profile editing, account deletion, review and report pages.
- `templates/base.html`, `templates/macros.html` and `static/`: shared layout, components, stylesheet, self-hosted fonts and the hero illustration. Sources and licenses are listed in `static/img/CREDITS.txt`.
- `messaging.py`: Anthony's conversation, message and exchange blueprint. One set of raw-SQL operations serves both the JSON API and the `/messages` and `/exchanges` pages (templates in `templates/messaging/`).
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
docker compose exec -T flask python tests/test_accounts_profiles.py
docker compose exec -T flask python tests/test_admin.py
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql --table -u"$MYSQL_USER" "$MYSQL_DATABASE"' < sql/03_verify.sql
```

To show email confirmation in the database, register on the site and run this before and after opening the link (times are UTC):

```sh
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql --table -u"$MYSQL_USER" "$MYSQL_DATABASE"' < sql/demo_email_verification.sql
```

The integration suite uses temporary users and removes their records afterwards. The verification SQL includes dataset-snapshot checks evaluated against the generator's fixed --now timestamp; those historical snapshot expectations need interpretation after genuine application activity changes the records. They are not all permanent SQL constraints.

Each file under sql/crud/ contains a member's standalone SQL examples. Run one with the same MySQL command and its file path. Transactions end in ROLLBACK so examples preserve the seed.

## How to check FR-01 to FR-05

Start:

- Run `docker compose up -d --build`.
- Open the site: http://127.0.0.1:5001
- Open Mailpit: http://localhost:8025
- Use a new email for every account, for example `check1@example.com`.
- Demo password: `SkillsDemo2026!`

Check:

- **Register (FR-01):** go to `/register`. A password under 8 characters is refused. A correct form shows "Check your inbox".
- **Sign in before confirming (FR-02):** it is refused.
- **Confirm (FR-01):** open the email in Mailpit and click "Confirm my email". Now you can sign in.
- **New link (FR-01):** register a second account and click "Send a new link". The old link stops working. The new one works.
- **Sign in and out (FR-02):** use your username or your email. While signed in, `/login` and `/register` send you to the home page.
- **Change password (FR-03):** go to `/account`. A wrong current password is refused.
- **Forgot password (FR-03):** sign out and go to `/forgot`. Open the email and choose a new password. The link works once, for 30 minutes.
- **Change email (FR-04):** go to `/account`. An email that is already used is refused. A new email gets a link. The email changes only after you click it.
- **Contact sharing (FR-05, Q-02):** sign in as demo1 and open `/contacts`. You see demo2's email and phone. Click "Stop sharing my details" and they disappear. Click "Share my details" and they come back.
- **Access control (NFR-01):** signed out, http://127.0.0.1:5001/api/me/profile gives 401. As demo1, http://127.0.0.1:5001/api/admin/stats gives 403.
- **Link audit (Q-01):** sign in as admin1 and open `/admin/tokens`. It shows the unused and expired links of each user.

Automatic tests:

- `docker compose exec -T flask python tests/test_accounts_profiles.py` should end with `PASS: 64 checks`.
- `docker compose exec -T flask python tests/test_email_flow.py` should end with `23 of 23 checks passed`. It reads the real emails in Mailpit.
- `docker compose exec -T flask python tests/test_milestone_fixes.py` should end with `23 of 23 checks passed`.
- Each test removes its test accounts at the end.

## Native database setup

For an existing MySQL server, run these from the repository root, replacing YOUR_MYSQL_USER:

```sh
mysql -u YOUR_MYSQL_USER -p < sql/00_create_database.sql
mysql -u YOUR_MYSQL_USER -p skills_exchange < sql/01_schema.sql
mysql -u YOUR_MYSQL_USER -p skills_exchange < sql/02_seed.sql
```

Use an empty schema. The entry points use mysql-client SOURCE commands; in an SQL editor, use schema_complete.sql and seed_complete.sql instead. Do not execute both forms or use --force to ignore errors. There are no destructive resets in the demo import scripts; MySQL DDL commits automatically.

See VALIDATION.txt for current results, PERFORMANCE.md for the scaling experiment, and GENERATOR_INTEGRATION.md for provenance, backups and compatibility changes. No Git commits or pushes were made by this integration.
