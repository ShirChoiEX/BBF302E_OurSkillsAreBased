-- Run after seeding. Expected row counts are for the default (small) seed.
-- The large sets have other counts; see data/manifest.json or the README.
SELECT 'User' AS table_name, COUNT(*) AS actual_rows, 50 AS expected_rows FROM `User`
UNION ALL SELECT 'AuthToken', COUNT(*), 35 FROM AuthToken
UNION ALL SELECT 'UserProfile', COUNT(*), 50 FROM UserProfile
UNION ALL SELECT 'Skill', COUNT(*), 15 FROM Skill
UNION ALL SELECT 'UserSkill', COUNT(*), 160 FROM UserSkill
UNION ALL SELECT 'Conversation', COUNT(*), 110 FROM Conversation
UNION ALL SELECT 'Message', COUNT(*), 1500 FROM Message
UNION ALL SELECT 'ExchangeRequest', COUNT(*), 180 FROM ExchangeRequest
UNION ALL SELECT 'ExchangeConsent', COUNT(*), 120 FROM ExchangeConsent
UNION ALL SELECT 'Review', COUNT(*), 180 FROM Review
UNION ALL SELECT 'Report', COUNT(*), 60 FROM Report
UNION ALL SELECT 'SystemSetting', COUNT(*), 6 FROM SystemSetting;

-- Display the primary, foreign, unique and check constraints actually installed.
SELECT TABLE_NAME, CONSTRAINT_NAME, CONSTRAINT_TYPE
FROM information_schema.TABLE_CONSTRAINTS
WHERE CONSTRAINT_SCHEMA = DATABASE()
ORDER BY TABLE_NAME, CONSTRAINT_TYPE, CONSTRAINT_NAME;

-- Business rules that CHECK and FOREIGN KEY constraints cannot express.
-- Every row must show violations = 0. They are application responsibilities in Milestone 2.
-- @now is the time the generated data ends at (generate_data.py --now).
SET @now = '2026-12-07 08:00:00';

SELECT check_name, violations FROM (

-- IR-05: only the two participants can send messages in a conversation
SELECT 'IR-05 message sender is a participant' AS check_name, COUNT(*) AS violations
FROM Message m JOIN Conversation c ON c.conversation_id = m.conversation_id
WHERE m.sender_id NOT IN (c.user_low_id, c.user_high_id)

UNION ALL
-- IR-06: a request uses each side's own OFFER listing, between the conversation's participants
-- Requester, recipient and conversation are derived from the two listings (ExchangeRequestUsers),
-- so a request is between its conversation's participants by construction. Every request must
-- still have a conversation for its two listing owners, and the owners must differ.
SELECT 'IR-06 request has a conversation between two different users', COUNT(*)
FROM ExchangeRequest r
WHERE r.request_id NOT IN (SELECT request_id FROM ExchangeRequestUsers WHERE requester_id <> recipient_id)

UNION ALL
-- Requester and recipient are the listing owners (see ExchangeRequestUsers), so ownership
-- holds by construction; the listings must still be OFFER listings.
SELECT 'IR-06 requester listing is an OFFER', COUNT(*)
FROM ExchangeRequest r JOIN UserSkill us ON us.user_skill_id = r.requester_skill_id
WHERE us.skill_type <> 'OFFER'

UNION ALL
SELECT 'IR-06 recipient listing is an OFFER', COUNT(*)
FROM ExchangeRequest r JOIN UserSkill us ON us.user_skill_id = r.recipient_skill_id
WHERE us.skill_type <> 'OFFER'

UNION ALL
SELECT 'IR-06 request made after the conversation started', COUNT(*)
FROM ExchangeRequestUsers r JOIN Conversation c ON c.conversation_id = r.conversation_id
WHERE r.created_at < c.created_at

UNION ALL
SELECT 'Responded requests have responded_at, pending ones do not', COUNT(*)
FROM ExchangeRequest
WHERE (status = 'PENDING' AND responded_at IS NOT NULL)
   OR (status IN ('ACCEPTED','REJECTED','COMPLETED') AND responded_at IS NULL)

UNION ALL
-- IR-08: reviews only for completed exchanges, by a participant about the other one, after completion
SELECT 'IR-08 review only for COMPLETED exchange', COUNT(*)
FROM Review v JOIN ExchangeRequest r ON r.request_id = v.exchange_request_id
WHERE r.status <> 'COMPLETED'

UNION ALL
SELECT 'IR-08 reviewer and reviewed are the two participants', COUNT(*)
FROM Review v JOIN ExchangeRequestUsers r ON r.request_id = v.exchange_request_id
WHERE NOT ((v.reviewer_id = r.requester_id AND v.reviewed_user_id = r.recipient_id)
        OR (v.reviewer_id = r.recipient_id AND v.reviewed_user_id = r.requester_id))

UNION ALL
SELECT 'IR-08 review written after completion', COUNT(*)
FROM Review v JOIN ExchangeRequest r ON r.request_id = v.exchange_request_id
WHERE v.created_at < r.completed_at

UNION ALL
-- IR-09: contact consent only for accepted or completed exchanges, by a participant, after acceptance
SELECT 'IR-09 consent only for ACCEPTED/COMPLETED', COUNT(*)
FROM ExchangeConsent x JOIN ExchangeRequest r ON r.request_id = x.request_id
WHERE r.status NOT IN ('ACCEPTED','COMPLETED')

UNION ALL
SELECT 'IR-09 consent given by a participant', COUNT(*)
FROM ExchangeConsent x JOIN ExchangeRequestUsers r ON r.request_id = x.request_id
WHERE x.user_id NOT IN (r.requester_id, r.recipient_id)

UNION ALL
SELECT 'IR-09 consent given after acceptance', COUNT(*)
FROM ExchangeConsent x JOIN ExchangeRequest r ON r.request_id = x.request_id
WHERE x.consented_at < r.responded_at

UNION ALL
-- IR-10: a conversation report is about a participant, sent by the other participant or opened by an
-- admin who read the chat (FR-17); reports are handled by admins
SELECT 'IR-10 conversation report is between participants or by an admin', COUNT(*)
FROM Report p JOIN Conversation c ON c.conversation_id = p.conversation_id
JOIN User a ON a.user_id = p.reporter_id
WHERE p.reported_user_id NOT IN (c.user_low_id, c.user_high_id)
   OR (p.reporter_id NOT IN (c.user_low_id, c.user_high_id) AND a.role <> 'ADMIN')

UNION ALL
SELECT 'IR-10 handler is an ADMIN', COUNT(*)
FROM Report p JOIN User a ON a.user_id = p.handled_by_id
WHERE a.role <> 'ADMIN'

UNION ALL
SELECT 'SystemSetting changes made by an ADMIN', COUNT(*)
FROM SystemSetting s JOIN User a ON a.user_id = s.updated_by_id
WHERE a.role <> 'ADMIN'

UNION ALL
SELECT 'OPEN reports have no handler, handled ones do', COUNT(*)
FROM Report
WHERE (status = 'OPEN' AND handled_by_id IS NOT NULL)
   OR (status <> 'OPEN' AND handled_by_id IS NULL)

UNION ALL
-- IR-17: the listing a conversation was started from belongs to one of its participants
SELECT 'IR-17 initiating listing belongs to a participant', COUNT(*)
FROM Conversation c JOIN UserSkill us ON us.user_skill_id = c.initiated_from_user_skill_id
WHERE us.user_id NOT IN (c.user_low_id, c.user_high_id)

UNION ALL
-- account states
SELECT 'PENDING users have no activity', COUNT(*)
FROM User u
WHERE u.status = 'PENDING' AND (
      EXISTS (SELECT 1 FROM UserSkill s WHERE s.user_id = u.user_id)
   OR EXISTS (SELECT 1 FROM Conversation c WHERE u.user_id IN (c.user_low_id, c.user_high_id))
   OR EXISTS (SELECT 1 FROM ExchangeRequestUsers r WHERE u.user_id IN (r.requester_id, r.recipient_id))
   OR EXISTS (SELECT 1 FROM Report p WHERE p.reporter_id = u.user_id))

UNION ALL
SELECT 'PENDING users are unverified, others verified', COUNT(*)
FROM User
WHERE (status = 'PENDING' AND verified_at IS NOT NULL)
   OR (status <> 'PENDING' AND verified_at IS NULL)

UNION ALL
SELECT 'DELETED users have no active listings', COUNT(*)
FROM UserSkill s JOIN User u ON u.user_id = s.user_id
WHERE u.status = 'DELETED' AND s.is_active = 1

UNION ALL
SELECT 'BANNED users have a RESOLVED report against them', COUNT(*)
FROM User u
WHERE u.status = 'BANNED'
  AND NOT EXISTS (SELECT 1 FROM Report p WHERE p.reported_user_id = u.user_id AND p.status = 'RESOLVED')

UNION ALL
SELECT 'Admins have no skill listings', COUNT(*)
FROM UserSkill s JOIN User u ON u.user_id = s.user_id
WHERE u.role = 'ADMIN'

UNION ALL
SELECT 'Every user has exactly one profile', COUNT(*)
FROM User u LEFT JOIN UserProfile p ON p.user_id = u.user_id
WHERE p.user_id IS NULL

UNION ALL
SELECT 'Latest used CHANGE_EMAIL token matches current email', COUNT(*)
FROM AuthToken t JOIN User u ON u.user_id = t.user_id
WHERE t.purpose = 'CHANGE_EMAIL' AND t.used_at IS NOT NULL
  AND t.used_at = (SELECT MAX(t2.used_at) FROM AuthToken t2
                   WHERE t2.user_id = t.user_id AND t2.purpose = 'CHANGE_EMAIL' AND t2.used_at IS NOT NULL)
  AND t.pending_email <> u.email

UNION ALL
-- time order
SELECT 'Messages sent after the conversation started', COUNT(*)
FROM Message m JOIN Conversation c ON c.conversation_id = m.conversation_id
WHERE m.sent_at < c.created_at

UNION ALL
SELECT 'Messages sent after the sender registered', COUNT(*)
FROM Message m JOIN User u ON u.user_id = m.sender_id
WHERE m.sent_at < u.created_at

UNION ALL
SELECT 'No messages from a user after deletion', COUNT(*)
FROM Message m JOIN User u ON u.user_id = m.sender_id
WHERE u.deleted_at IS NOT NULL AND m.sent_at > u.deleted_at

UNION ALL
SELECT 'Listings created after the owner registered', COUNT(*)
FROM UserSkill s JOIN User u ON u.user_id = s.user_id
WHERE s.created_at < u.created_at

UNION ALL
SELECT 'last_active_at covers the user''s last message', COUNT(*)
FROM User u JOIN (SELECT sender_id, MAX(sent_at) last_sent FROM Message GROUP BY sender_id) x
  ON x.sender_id = u.user_id
WHERE u.last_active_at IS NULL OR u.last_active_at < x.last_sent

UNION ALL
SELECT 'Nothing is dated in the future', COUNT(*)
FROM (SELECT created_at t FROM User UNION ALL SELECT last_active_at FROM User
      UNION ALL SELECT verified_at FROM User UNION ALL SELECT deleted_at FROM User
      UNION ALL SELECT sent_at FROM Message UNION ALL SELECT read_at FROM Message
      UNION ALL SELECT created_at FROM ExchangeRequest UNION ALL SELECT completed_at FROM ExchangeRequest
      UNION ALL SELECT consented_at FROM ExchangeConsent UNION ALL SELECT revoked_at FROM ExchangeConsent
      UNION ALL SELECT created_at FROM Review UNION ALL SELECT created_at FROM Report
      UNION ALL SELECT created_at FROM AuthToken UNION ALL SELECT used_at FROM AuthToken) d
WHERE d.t > @now

) checks;
