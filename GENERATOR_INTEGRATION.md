# Generator integration — 10 December 2026

Base: team main commit 6310934. The generator and scripts/templates.py were imported
unchanged from GitHub; requirements-data.txt, the seed data and verification SQL
also match that commit. No second synthetic generator remains in performance.py.

The local main pointer now matches the fetched team history. The earlier pointer
was preserved as codex/backup-before-generator-integration-20261210. Uncommitted
work was backed up in the Git-ignored local-backups/generator-integration-20261210/.
No Git commit, remote push or remote-history rewrite was performed.

The combined app reuses the team auth.py, db.py and messaging.py blueprint.
Local app.py keeps login, profile, discovery, consent, review and admin features.
Messaging integration adds other_username, last_message and sender last_active_at;
it does not replace Anthony's chat/exchange implementation. Conversation POST now
uses other_user_id and optional initiated_from_user_skill_id. New chats return 201;
existing ones return 200. A requester accepting their own request returns 403.

Demo login uses demo1/demo2/demo3 or admin1/admin2 and the generator's documented
development password. Performance user/chat IDs are read from the actual ACTIVE demo1 records instead
of assuming user 3 or the old perf3 username. Search uses the validated Python
keyword at every size for a consistent comparison.
The four named sizes and differing populations are documented in PERFORMANCE.md.

Demo seed runs on bbf302e-skills_team_demo_data. The previous volume,
bbf302e-skills_mysql_data, was retained without being reset or removed. Performance
work replaces only the disposable skills_performance database after an explicit
reset option and a database-name guard.

Older measurements/reports are archived under
evidence/archive/2026-12-09-original-generator/. Do not present them as results of
the teammate generator or compare their latency directly with the new experiment.
The current CSV/graph/report use the refreshed measurements.

Rafi and Sarvar CRUD examples were adapted to current generated records and
validated with positive affected-row counts. All five example files roll back.
