"""Read queries shared by Flask and the performance measurements."""
MESSAGE_HISTORY = '''SELECT message_id,sender_id,message_text,sent_at,read_at
FROM Message WHERE conversation_id=%s ORDER BY sent_at DESC,message_id DESC LIMIT 20'''

POPULAR_USERS = '''SELECT u.user_id,u.username,u.full_name,
COALESCE(r.average_rating,0) AS average_rating,COALESCE(r.review_count,0) AS review_count,
COALESCE(e.completed_count,0) AS completed_count,
IF(COALESCE(r.review_count,0)>=3,COALESCE(r.average_rating,0)/5,0)*w.rating_weight
+LEAST(COALESCE(e.completed_count,0)/10,1)*w.exchange_weight
+IF(u.last_active_at>=UTC_TIMESTAMP()-INTERVAL 30 DAY,1,0)*w.activity_weight AS score
FROM `User` u
CROSS JOIN (SELECT MAX(CASE WHEN setting_key='rating_weight' THEN setting_value END) AS rating_weight,
MAX(CASE WHEN setting_key='exchange_weight' THEN setting_value END) AS exchange_weight,
MAX(CASE WHEN setting_key='activity_weight' THEN setting_value END) AS activity_weight FROM SystemSetting) w
LEFT JOIN (SELECT reviewed_user_id,AVG(rating) AS average_rating,COUNT(*) AS review_count
FROM Review GROUP BY reviewed_user_id) r ON r.reviewed_user_id=u.user_id
LEFT JOIN (SELECT user_id,COUNT(*) AS completed_count FROM (
SELECT requester_id AS user_id FROM ExchangeRequest WHERE status='COMPLETED'
UNION ALL SELECT recipient_id FROM ExchangeRequest WHERE status='COMPLETED') x GROUP BY user_id) e ON e.user_id=u.user_id
WHERE u.status='ACTIVE' ORDER BY score DESC,u.user_id'''

RECOMMENDATIONS = "WITH matches AS (\n    SELECT theirs.user_id,\n        CAST(SUM(mine.skill_type='LEARN' AND theirs.skill_type='OFFER') AS UNSIGNED) AS offered_matches,\n        CAST(SUM(mine.skill_type='OFFER' AND theirs.skill_type='LEARN') AS UNSIGNED) AS wanted_matches\n    FROM UserSkill mine\n    JOIN UserSkill theirs ON theirs.skill_id=mine.skill_id AND theirs.skill_type<>mine.skill_type\n    JOIN Skill s ON s.skill_id=mine.skill_id AND s.is_active=TRUE\n    WHERE mine.user_id=%s AND mine.is_active=TRUE AND theirs.is_active=TRUE\n    GROUP BY theirs.user_id\n), blocked AS (\n    SELECT recipient_id AS user_id FROM ExchangeRequest WHERE requester_id=%s AND status IN ('PENDING','ACCEPTED')\n    UNION SELECT requester_id FROM ExchangeRequest WHERE recipient_id=%s AND status IN ('PENDING','ACCEPTED')\n)\nSELECT u.user_id,u.username,m.offered_matches,m.wanted_matches,COALESCE(r.average_rating,0) AS average_rating\nFROM matches m JOIN `User` u ON u.user_id=m.user_id\nLEFT JOIN (SELECT reviewed_user_id,AVG(rating) AS average_rating FROM Review GROUP BY reviewed_user_id) r ON r.reviewed_user_id=u.user_id\nLEFT JOIN blocked b ON b.user_id=u.user_id\nWHERE u.status='ACTIVE' AND u.user_id<>%s AND b.user_id IS NULL\nORDER BY (m.offered_matches>0 AND m.wanted_matches>0) DESC,\n(m.offered_matches+m.wanted_matches) DESC,average_rating DESC,u.user_id LIMIT 10\n"

SEARCH_USERS = "SELECT u.user_id,u.username,u.full_name,\n        COALESCE(r.average_rating,0) AS average_rating,\n        COUNT(DISTINCT us.skill_id) AS matching_skills,\n        COUNT(DISTINCT us.skill_id)*COALESCE((SELECT setting_value FROM SystemSetting WHERE setting_key='skill_match_weight'),0.3)\n        +COALESCE(r.average_rating,0)*COALESCE((SELECT setting_value FROM SystemSetting WHERE setting_key='rating_weight'),0.35)\n        +IF(u.last_active_at>=UTC_TIMESTAMP()-INTERVAL 30 DAY,1,0)*COALESCE((SELECT setting_value FROM SystemSetting WHERE setting_key='activity_weight'),0.1) AS score\n        FROM `User` u JOIN UserSkill us ON us.user_id=u.user_id\n        JOIN Skill s ON s.skill_id=us.skill_id\n        LEFT JOIN UserProfile p ON p.user_id=u.user_id\n        LEFT JOIN (SELECT reviewed_user_id,AVG(rating) AS average_rating FROM Review GROUP BY reviewed_user_id) r ON r.reviewed_user_id=u.user_id\n        WHERE u.status='ACTIVE' AND us.is_active=TRUE AND s.is_active=TRUE AND us.skill_type=%s\n        AND (s.skill_name LIKE %s OR s.category LIKE %s OR u.username LIKE %s OR p.bio LIKE %s)\n        AND (%s='' OR s.category=%s) AND (%s='' OR FIELD(us.proficiency,'BEGINNER','INTERMEDIATE','ADVANCED')>=FIELD(%s,'BEGINNER','INTERMEDIATE','ADVANCED'))\n        AND COALESCE(r.average_rating,0)>=%s\n        GROUP BY u.user_id,r.average_rating ORDER BY score DESC,u.user_id LIMIT %s OFFSET %s"
