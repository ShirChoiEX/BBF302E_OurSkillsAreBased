-- Nigar Hajiyeva: User, AuthToken, ExchangeConsent
START TRANSACTION;
SELECT user_id, username, status FROM `User` ORDER BY user_id LIMIT 10;
UPDATE `User` SET last_active_at = '2026-12-04 09:00:00' WHERE user_id = 3;
SELECT token_id, purpose, expires_at, used_at FROM AuthToken WHERE user_id = 12;
UPDATE AuthToken SET used_at = '2026-01-21 06:00:00' WHERE token_id = 5 AND used_at IS NULL;
SELECT request_id, user_id, revoked_at FROM ExchangeConsent WHERE request_id = 2;
UPDATE ExchangeConsent SET revoked_at = '2026-11-30 10:00:00' WHERE request_id = 2 AND user_id = (SELECT requester_id FROM ExchangeRequestUsers WHERE request_id = 2);
-- Q-01: accounts with waiting or expired, unused email links in the last year
SELECT u.user_id, u.username, u.status,
       COUNT(*) AS tokens,
       SUM(CASE WHEN t.used_at IS NULL AND t.expires_at > UTC_TIMESTAMP() THEN 1 ELSE 0 END) AS waiting,
       SUM(CASE WHEN t.used_at IS NULL AND t.expires_at <= UTC_TIMESTAMP() THEN 1 ELSE 0 END) AS expired,
       MAX(t.created_at) AS last_created
FROM AuthToken t
JOIN `User` u ON u.user_id = t.user_id
WHERE t.created_at >= UTC_TIMESTAMP() - INTERVAL 365 DAY
GROUP BY u.user_id, u.username, u.status
HAVING waiting > 0 OR expired > 0
ORDER BY expired DESC, waiting DESC, u.user_id;

-- Q-02: partner contact details for user 3, only where both participants consent
SELECT e.request_id, p.contact_email, p.contact_phone
FROM ExchangeRequestUsers e
JOIN ExchangeConsent c ON c.request_id = e.request_id
JOIN `User` partner ON partner.user_id = IF(e.requester_id = 3, e.recipient_id, e.requester_id)
JOIN UserProfile p ON p.user_id = partner.user_id
WHERE 3 IN (e.requester_id, e.recipient_id) AND e.status IN ('ACCEPTED', 'COMPLETED')
GROUP BY e.request_id, p.contact_email, p.contact_phone
HAVING COUNT(CASE WHEN c.revoked_at IS NULL THEN 1 END) = 2;
ROLLBACK;
