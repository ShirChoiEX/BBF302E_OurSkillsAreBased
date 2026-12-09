-- Nigar Hajiyeva: User, AuthToken, ExchangeConsent
START TRANSACTION;
SELECT user_id, username, status FROM `User` ORDER BY user_id LIMIT 10;
UPDATE `User` SET last_active_at = '2026-12-04 09:00:00' WHERE user_id = 3;
SELECT token_id, purpose, expires_at, used_at FROM AuthToken WHERE user_id = 12;
UPDATE AuthToken SET used_at = '2026-01-21 06:00:00' WHERE token_id = 5 AND used_at IS NULL;
SELECT request_id, user_id, revoked_at FROM ExchangeConsent WHERE request_id = 2;
UPDATE ExchangeConsent SET revoked_at = '2026-11-30 10:00:00' WHERE request_id = 2 AND user_id = (SELECT requester_id FROM ExchangeRequest WHERE request_id = 2);
ROLLBACK;
