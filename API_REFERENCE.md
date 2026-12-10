# Milestone 3 API and demonstration

Start: `docker compose up -d --build`. Open http://127.0.0.1:5001/. The Jinja page supports public search, login and an interactive JSON request form. Seeded demo1/demo2 and admin admin1 use the demo password documented in README.md. Store no real credentials in examples or evidence.

For protected requests send `Authorization: Bearer TOKEN_FROM_LOGIN`. Login accepts JSON `identifier` and `password`; it returns a one-hour JWT. Every protected request checks the account's current ACTIVE status in MySQL. Changing the browser's user ID cannot impersonate another account.

## Routes

| Path | Methods | Access | Purpose / revised M2 requirements |
|---|---|---|---|
| / | GET | Public | Jinja catalog and interactive demo |
| /health | GET | Public | Database name and current user count |
| /api/register | POST | Public | Create PENDING User and UserProfile atomically; FR-01 partial |
| /api/login | POST | Public | Verify bcrypt password and ACTIVE status; issue JWT; FR-02 |
| /api/skills | GET | Public | Active skill catalog; optional q keyword |
| /api/users/{id} | GET | Public | Public profile, listings, rating and latest 20 reviews; FR-07 |
| /api/me/profile | GET, PATCH | Signed in | Read/edit own bio, image URL and contact fields; FR-06 |
| /api/me | DELETE | Signed in + password | Soft-delete account, clear profile and deactivate listings in one transaction; FR-08 |
| /api/listings | POST | Signed in | Add or reactivate own listing; FR-11 |
| /api/listings/{id} | PATCH, DELETE | Owner | Edit proficiency/description or deactivate; FR-11 |
| /api/search | GET | Public | Search skills/categories/usernames/bios; category, type, proficiency, min_rating, page; FR-12 |
| /api/popular | GET | Public | Top 10 active users and five most-offered skills; FR-13 |
| /api/recommendations | GET | Signed in | Mutual/one-way skill matches, exclusions, fallback and explanation; FR-14 |
| /api/me/ranking | GET | Signed in | Own popularity rank and components; FR-15 |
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
| /api/admin/reports | GET | Admin | Status-filtered moderation list; FR-17 partial filters |
| /api/admin/reports/{id}/messages | GET | Admin | Inspect only a report-linked OPEN/UNDER_REVIEW chat; access logged; FR-17 |
| /api/admin/reports/{id} | PATCH | Admin | Resolve/update report; optional atomic ban/unban; FR-17, FR-18 |
| /api/admin/stats | GET | Admin | User/request states, messages, open reports, 7/30-day activity; FR-19 partial |
| /api/admin/settings | GET, PATCH | Admin | Read/update approved numeric weights and limits; FR-16 |
| /api/admin/skills | POST | Admin | Create catalog skill; FR-20 |
| /api/admin/skills/{id} | PATCH, DELETE | Admin | Edit or deactivate catalog skill; FR-20 |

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
- Moderation PATCH: `{"status":"RESOLVED","ban":true}`. Omit ban for a report-only update.
- Setting PATCH: `{"setting_key":"rating_weight","setting_value":0.35}`
- Catalog POST/PATCH: `{"skill_name":"Academic Writing","category":"Communication","description":"Essay practice."}`
- Account DELETE: `{"password":"YOUR_PASSWORD"}`

Protected messaging/exchange routes use the team auth.py and messaging.py modules. Each modifying request uses raw SQL and explicit commit; errors roll back during connection teardown. Responses: 200 successful read/update, 201 creation, 400 invalid input, 401 missing/invalid login, 403 wrong actor/role, 404 missing resource, 409 duplicate/constraint/state conflict, 503 database failure. JSON input is required for routes that consume a body. Search/profile/listing features use the documented page limits. Messaging uses the team blueprint: inbox/exchange lists cap at 100, message history returns 50 records with before_id pagination, and message search caps at 50. History GET returns each fetched page chronologically and marks received records on that page as read. Exchange history supports direction and status filters.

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

Email verification delivery, password reset/change, email-change links and AuthToken maintenance remain for M4 (FR-01 partial, FR-03/04 not implemented). Registration intentionally cannot activate an account. Use seeded ACTIVE accounts for the M3 demo. Logout clears the browser token; server-side token revocation is not implemented. Report reason/date filters and weekly registrations remain partial. Public reviews show the latest 20 without review pagination. Search weights map text matching to the existing skill_match_weight; popularity uses a fixed minimum of three reviews and normalization of ten completed exchanges. Broader production hardening and final UI remain future work.
