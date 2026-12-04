-- Run after seeding. Expected row counts are listed below.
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

-- Each of the following queries should return zero rows.
-- Cross-table rules below are planned application responsibilities in Milestone 2.
SELECT m.message_id FROM Message m JOIN Conversation c USING (conversation_id)
WHERE m.sender_id NOT IN (c.user_low_id, c.user_high_id) OR m.sent_at < c.created_at;

SELECT e.request_id FROM ExchangeRequest e
JOIN Conversation c ON c.conversation_id = e.conversation_id
JOIN UserSkill a ON a.user_skill_id = e.requester_skill_id
JOIN UserSkill b ON b.user_skill_id = e.recipient_skill_id
WHERE LEAST(e.requester_id,e.recipient_id) <> c.user_low_id
   OR GREATEST(e.requester_id,e.recipient_id) <> c.user_high_id
   OR a.user_id <> e.requester_id OR b.user_id <> e.recipient_id
   OR a.skill_type <> 'OFFER' OR b.skill_type <> 'OFFER';

SELECT r.review_id FROM Review r JOIN ExchangeRequest e ON e.request_id = r.exchange_request_id
WHERE e.status <> 'COMPLETED' OR r.created_at < e.completed_at
   OR NOT ((r.reviewer_id=e.requester_id AND r.reviewed_user_id=e.recipient_id)
        OR (r.reviewer_id=e.recipient_id AND r.reviewed_user_id=e.requester_id));

SELECT ec.request_id, ec.user_id FROM ExchangeConsent ec
JOIN ExchangeRequest e USING (request_id)
WHERE e.status NOT IN ('ACCEPTED','COMPLETED')
   OR ec.user_id NOT IN (e.requester_id,e.recipient_id)
   OR ec.consented_at < e.responded_at;

SELECT c.conversation_id FROM Conversation c
JOIN UserSkill us ON us.user_skill_id = c.initiated_from_user_skill_id
WHERE us.user_id NOT IN (c.user_low_id,c.user_high_id);

SELECT r.report_id FROM Report r JOIN `User` u ON u.user_id=r.handled_by_id
WHERE u.role <> 'ADMIN';
SELECT s.setting_key FROM SystemSetting s JOIN `User` u ON u.user_id=s.updated_by_id
WHERE u.role <> 'ADMIN';
SELECT r.report_id FROM Report r JOIN Conversation c USING (conversation_id)
WHERE LEAST(r.reporter_id,r.reported_user_id) <> c.user_low_id
   OR GREATEST(r.reporter_id,r.reported_user_id) <> c.user_high_id;
