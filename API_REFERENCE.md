# Milestone 3 API and demonstration

Start: `docker compose up -d --build`. Open http://127.0.0.1:5001/. The Jinja page supports public search, login and an interactive JSON request form. Seeded demo1/demo2 and admin admin1 use the demo password documented in README.md. Store no real credentials in examples or evidence.

For protected requests send `Authorization: Bearer TOKEN_FROM_LOGIN`. Login accepts JSON `identifier` and `password`; it returns a one-hour JWT. Every protected request checks the account's current ACTIVE status in MySQL. Changing the browser's user ID cannot impersonate another account.

## Routes

| Path | Methods | Access | Purpose / revised M2 requirements |
|---|---|---|---|
| / | GET | Public | Jinja catalog and interactive demo |
| /health | GET | Public | Database name and current user count |
| /api/register | POST | Public | Create PENDING User, UserProfile and VERIFY_EMAIL token, send the link; FR-01 |
| /api/login | POST | Public | Verify bcrypt password and ACTIVE status; issue JWT; FR-02 |
| /api/logout | POST | Signed in | Revoke the current JWT on the server; FR-02 |
| /api/skills | GET | Public | Active skill catalog; optional q keyword |
| /api/users/{id} | GET | Public | Public profile, listings, rating and reviews, 20 per page (?page=); FR-07 |
| /api/me/profile | GET, PATCH | Signed in | Read/edit own bio, image URL and contact fields; FR-06 |
| /api/me | DELETE | Signed in + password | Soft-delete account, clear profile and deactivate listings in one transaction; FR-08 |
| /api/listings | POST | Signed in | Add or reactivate own listing; FR-11 |
| /api/listings/{id} | PATCH, DELETE | Owner | Edit proficiency/description or deactivate; FR-11 |
| /api/search | GET | Public | Search skills/categories/usernames/bios; category, type, proficiency, min_rating, page; FR-12 |
| /api/popular | GET | Public | Top 10 active users and five most-offered skills; FR-13 |
| /api/recommendations | GET | Signed in | Mutual/one-way skill matches, exclusions, fallback and explanation; FR-14 |
| /api/me/ranking | GET | Signed in | Own rank among active users, score and its rating, exchange and activity components; equal scores share a rank; FR-15 |
| /api/conversations | GET, POST | Signed in | List chats by latest activity, other username, preview and unread count; create/reopen unique pair; FR-21, FR-23 |
| /api/conversations/{id}/messages | GET, POST | Participant | Read chronological pages, mark received messages read or send 1–2,000 characters; FR-22, FR-23, FR-24 |
| /api/messages | GET | Signed in | Search own messages across chats; required q (1–100 characters); FR-24 |
| /api/messages/{id}/read | PATCH | Recipient | Mark received message read; FR-23 |
| /api/exchanges | GET, POST | Signed in | Own exchange history or propose valid OFFER pair; FR-25 |
| /api/exchanges/{id}/status | PATCH | Participant with allowed transition | Accept/reject as recipient, cancel as requester, complete ACCEPTED exchange as participant; FR-25 |
| /api/exchanges/{id}/consent | GET, PUT, DELETE | Participant | Grant/re-grant/revoke; contacts only with mutual active consent; FR-05 |
| /api/exchanges/{id}/reviews | POST | Participant | One review per participant after completion; FR-09 |
| /api/reviews/{id} | PATCH, DELETE | Reviewer | Edit/remove own review; FR-09 |
| /api/reports | GET, POST | Signed in | Own reports or report another user/chat; FR-10 |
| /api/admin/reports | GET | Admin | Reports newest first, 100 per page; filters `status`, `reason` (contains), `from` and `to` (YYYY-MM-DD, UTC, both included), `page`; FR-17 |
| /api/admin/reports/priority | GET | Admin | Q-07: members with at least `min_open` (default 2) OPEN reports, with earlier resolved reports and chats to check; FR-17, FR-18 |
| /api/admin/reports/{id}/messages | GET | Admin | Inspect only a report-linked OPEN/UNDER_REVIEW chat; access logged; FR-17 |
| /api/admin/reports/{id} | PATCH | Admin | Resolve/update report; optional atomic ban/unban; a ban also cancels the member's incoming and outgoing PENDING exchange requests; FR-17, FR-18 |
| /api/admin/reports/{id} | DELETE | Admin | Delete a DISMISSED report; any other status returns 409, because a banned member must keep a RESOLVED report; FR-17 |
| /api/admin/reports/{id}/report-reporter | POST | Admin | Open a new report about the member who sent this chat report, while it is OPEN or UNDER_REVIEW; returns 201; FR-17 |
| /api/admin/stats | GET | Admin | User/request states, messages, open reports, 7/30-day activity and the last 8 weeks; FR-19 |
| /api/admin/activity | GET | Admin | Q-08: registrations, active members, messages, exchange requests by status and reports per week; `weeks` 1–52 (default 8); FR-19 |
| /api/admin/settings | GET, PATCH | Admin | Read/update approved numeric weights and limits; the last editor and time are recorded when a value changes; FR-16 |
| /api/admin/skills | POST | Admin | Create catalog skill; FR-20 |
| /api/admin/skills/{id} | PATCH, DELETE | Admin | Edit or deactivate catalog skill; FR-20 |

## Web pages (Milestone 4)

| Path | Methods | Access | Tables / SQL | FR |
|---|---|---|---|---|
| /register | GET, POST | Guest | INSERT User, UserProfile, AuthToken (VERIFY_EMAIL, 24 h); email sent before commit | FR-01 |
| /verify/{token} | GET | Public | SELECT AuthToken by SHA-256 hash; UPDATE AuthToken.used_at and User.status=ACTIVE | FR-01 |
| /verify/resend | GET, POST | Public | DELETE older unused link, INSERT new one; same reply for unknown emails | FR-01 |
| /login, /logout | GET, POST / POST | Public / Signed in | SELECT User; UPDATE last_active_at; JWT in HttpOnly cookie; logout revokes it | FR-02 |
| /forgot, /reset/{token} | GET, POST | Public | RESET_PASSWORD link (30 min, single use); UPDATE password_hash | FR-03 |
| /account, /account/password | GET / POST | Signed in | Check current password; UPDATE password_hash; older sessions stop working | FR-03 |
| /account/email, /confirm-email/{token} | POST / GET | Signed in / Public | CHANGE_EMAIL link with pending_email sent to the new address; UPDATE User.email | FR-04 |
| /contacts, /contacts/{request_id} | GET / POST | Participant | Q-02; INSERT or UPDATE ExchangeConsent (share, stop, share again) | FR-05 |
| /admin/tokens, /admin/tokens/cleanup | GET / POST | Admin | Q-01 with type and date filters; DELETE expired unused links | FR-01, FR-03, FR-04 |
| /profile/edit | GET, POST | Signed in | UPDATE UserProfile (bio, picture link, private contact email and phone) | FR-06 |
| /me, /users/{id} | GET | Public | Q-04 reputation summary, GROUP_CONCAT skills, rating breakdown, 5 reviews per page | FR-07 |
| /account/delete | POST | Signed in + password | Soft delete: User DELETED, listings off, profile cleared, pending requests canceled | FR-08 |
| /reviews, /reviews/{request_id}/new, /reviews/{id}/edit, /reviews/{id}/delete | GET / POST | Participant / Reviewer | Q-03; INSERT, UPDATE, DELETE Review | FR-09 |
| /reports | GET, POST | Signed in | INSERT Report (optional conversation); list own reports with status | FR-10 |
| /messages | GET | Signed in | Inbox: Conversation + last Message preview + unread COUNT, 20 per page; `q` searches own messages (LIKE, wildcards escaped) | FR-21, FR-24 |
| /messages/new | GET, POST | Signed in | Pick the member (username or user_id) and optionally one of their active OFFER listings; first message validated before anything is written; lock both ACTIVE accounts; reuse or INSERT Conversation (initiated_from_user_skill_id), then INSERT Message | FR-20, FR-25 |
| /listings/{id}/message | GET | Signed in | Start a chat directly from an active OFFER listing: redirects to /messages/new with that listing chosen. Link here from profile and search pages | FR-25 |
| /messages/{id} | GET, POST | Participant | History, 50 per page via before_id; received messages marked read (UPDATE read_at); in-chat search; POST INSERTs Message and updates last_active_at; with `Accept: application/json` it returns the new bubbles as `html` (201) or `error`, so the page does not reload | FR-22, FR-23, FR-24 |
| /messages/{id}/exchanges | POST | Participant | Propose from own and partner's active OFFER listings; duplicate open request refused; INSERT ExchangeRequest | FR-25 |
| /exchanges, /exchanges/{id}/status | GET / POST | Participant | Incoming/outgoing and status filters, 20 per page; accept/decline (recipient), cancel (requester), complete (either) with conditional UPDATE | FR-25 |
| /ranking | GET | Signed in | Own rank (DENSE_RANK), score and its components | FR-15 |
| /admin | GET | Admin | Dashboard: statistics, Q-07 repeated reports, Q-08 weekly activity | FR-17, FR-19 |
| /admin/reports, /admin/reports/{id} | GET / GET, POST | Admin | Filter reports; read the reported chat (logged); UPDATE Report, User and ExchangeRequest in one transaction; INSERT a report about the other person in the chat; DELETE a dismissed report | FR-17, FR-18 |
| /admin/settings | GET, POST | Admin | UPDATE SystemSetting; one invalid value saves nothing | FR-16 |

Server-side logout keeps revoked token IDs in memory until they expire (at most one hour); restarting Flask clears that list. Changing or resetting a password invalidates every older token, because each token carries a fingerprint of the password hash.

## JSON examples

- Listing: `{"skill_id":3,"skill_type":"OFFER","proficiency":"INTERMEDIATE","description":"Weekly Python practice."}`
- Profile PATCH: `{"bio":"I teach Python and want to learn SQL."}`
- Conversation POST: `{"other_user_id":4,"initiated_from_user_skill_id":10}`. The optional listing must be an active OFFER owned by the other participant; use an existing valid listing ID.
- Message POST: `{"message_text":"Would Saturday suit our session?"}`
- Exchange POST: `{"conversation_id":ID,"requester_skill_id":MY_OFFER_ID,"recipient_skill_id":THEIR_OFFER_ID}`. Select actual OFFER IDs owned by the participants.
- Status PATCH: `{"status":"ACCEPTED"}` then `{"status":"COMPLETED"}` after acceptance.
- Consent PUT/DELETE: `{}`. GET returns contacts only after both participants consent.
- Review POST/PATCH: `{"rating":5,"comment":"Helpful practice exercises."}`
- Report POST: `{"reported_user_id":4,"conversation_id":ID,"reason":"Missed session","details":"Agreed time was not respected."}`
- Moderation PATCH: `{"status":"RESOLVED","ban":true}`. Omit ban for a report-only update. `canceled_requests` in the response counts the PENDING exchange requests canceled by a ban. The last RESOLVED report of a banned member cannot change status until the member is unbanned (409). Accepted and completed exchanges are unchanged, and unbanning does not reopen canceled requests.
- Setting PATCH: `{"setting_key":"rating_weight","setting_value":0.35}`
- Catalog POST/PATCH: `{"skill_name":"Academic Writing","category":"Communication","description":"Essay practice."}`
- Account DELETE: `{"password":"YOUR_PASSWORD"}`

Protected messaging/exchange routes use the team auth.py and messaging.py modules. Each modifying request uses raw SQL and explicit commit; errors roll back during connection teardown. Responses: 200 successful read/update, 201 creation, 400 invalid input, 401 missing/invalid login, 403 wrong actor/role, 404 missing resource, 409 duplicate/constraint/state conflict, 503 database failure. JSON input is required for routes that consume a body. Search/profile/listing features use the documented page limits. Messaging uses the team blueprint: inbox/exchange lists return 100 records per `page` (default 1), message history returns 50 records with before_id pagination, and message search caps at 50. Search terms match literally: `%` and `_` are not wildcards. The JSON API and the /messages and /exchanges pages share the same SQL and rules in messaging.py. History GET returns each fetched page chronologically and marks received records on that page as read. Exchange history supports direction and status filters.

## Basic flow

1. Sign in as the first member. Update the profile and create an OFFER listing.
2. Sign in as another member in a second browser tab. Create their OFFER listing.
3. First member creates/reopens the conversation and sends a message.
4. First member proposes an exchange using the two owned OFFER IDs.
5. Recipient accepts. Participants grant consent separately; contact details now appear.
6. Either participant completes the exchange. Participants can review each other.
7. A member creates a report. Admin reviews the linked chat and resolves the report.

Use `docker compose exec -T flask python tests/test_workflow.py` for automated MySQL integration evidence. Temporary test users/records are removed; the suite never impersonates another GitHub contributor.

## Current limitations and consistency with M1/M2

No table or planned column was removed. The existing MySQL schema and 50-user sample stay in place. The revised M2 FR numbering is used throughout these docs. DELETE listing/catalog endpoints deactivate content to preserve historical references. Public profile responses never include contact details; private contact sharing requires mutual consent.

Email verification, password reset/change, email-change links, link cleanup, server-side logout and review pagination are implemented for M4 (see Web pages). Search weights map text matching to the existing skill_match_weight; popularity uses a fixed minimum of three reviews and normalization of ten completed exchanges. Broader production hardening and final UI remain future work.
