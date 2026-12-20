SELECT user_id, username, email, status, verified_at, created_at
FROM `User`
ORDER BY user_id DESC
LIMIT 3;

SELECT t.token_id, u.username, t.purpose, LEFT(t.token_hash, 12) AS hash_start,
       t.created_at, t.expires_at, t.used_at
FROM AuthToken t
JOIN `User` u ON u.user_id = t.user_id
ORDER BY t.token_id DESC
LIMIT 3;

SELECT status, COUNT(*) AS users
FROM `User`
GROUP BY status;
