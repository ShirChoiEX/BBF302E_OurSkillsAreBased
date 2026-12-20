"""Read queries shared by Flask and the performance measurements."""
MESSAGE_HISTORY = '''SELECT message_id,sender_id,message_text,sent_at,read_at
FROM Message WHERE conversation_id=%s ORDER BY sent_at DESC,message_id DESC LIMIT 20'''

POPULAR_USERS = '''SELECT u.user_id,u.username,u.full_name,
COALESCE(r.average_rating,0) AS average_rating,COALESCE(r.review_count,0) AS review_count,
COALESCE(e.completed_count,0) AS completed_count,
IF(COALESCE(r.review_count,0)>=3,COALESCE(r.average_rating,0)/5,0)*w.rating_weight
+LEAST(COALESCE(e.completed_count,0)/10,1)*w.exchange_weight
+IF(u.last_active_at>=UTC_TIMESTAMP()-INTERVAL 30 DAY,1,0)*w.activity_weight AS score,
IF(COALESCE(r.review_count,0)>=3,COALESCE(r.average_rating,0)/5,0)*w.rating_weight AS rating_component,
LEAST(COALESCE(e.completed_count,0)/10,1)*w.exchange_weight AS exchange_component,
IF(u.last_active_at>=UTC_TIMESTAMP()-INTERVAL 30 DAY,1,0)*w.activity_weight AS activity_component
FROM `User` u
CROSS JOIN (SELECT MAX(CASE WHEN setting_key='rating_weight' THEN setting_value END) AS rating_weight,
MAX(CASE WHEN setting_key='exchange_weight' THEN setting_value END) AS exchange_weight,
MAX(CASE WHEN setting_key='activity_weight' THEN setting_value END) AS activity_weight FROM SystemSetting) w
LEFT JOIN (SELECT reviewed_user_id,AVG(rating) AS average_rating,COUNT(*) AS review_count
FROM Review GROUP BY reviewed_user_id) r ON r.reviewed_user_id=u.user_id
LEFT JOIN (SELECT user_id,COUNT(*) AS completed_count FROM (
SELECT requester_id AS user_id FROM ExchangeRequestUsers WHERE status='COMPLETED'
UNION ALL SELECT recipient_id FROM ExchangeRequestUsers WHERE status='COMPLETED') x GROUP BY user_id) e ON e.user_id=u.user_id
WHERE u.status='ACTIVE' ORDER BY score DESC,u.user_id'''

RECOMMENDATIONS = "WITH matches AS (\n    SELECT theirs.user_id,\n        CAST(SUM(mine.skill_type='LEARN' AND theirs.skill_type='OFFER') AS UNSIGNED) AS offered_matches,\n        CAST(SUM(mine.skill_type='OFFER' AND theirs.skill_type='LEARN') AS UNSIGNED) AS wanted_matches\n    FROM UserSkill mine\n    JOIN UserSkill theirs ON theirs.skill_id=mine.skill_id AND theirs.skill_type<>mine.skill_type\n    JOIN Skill s ON s.skill_id=mine.skill_id AND s.is_active=TRUE\n    WHERE mine.user_id=%s AND mine.is_active=TRUE AND theirs.is_active=TRUE\n    GROUP BY theirs.user_id\n), blocked AS (\n    SELECT recipient_id AS user_id FROM ExchangeRequestUsers WHERE requester_id=%s AND status IN ('PENDING','ACCEPTED')\n    UNION SELECT requester_id FROM ExchangeRequestUsers WHERE recipient_id=%s AND status IN ('PENDING','ACCEPTED')\n)\nSELECT u.user_id,u.username,m.offered_matches,m.wanted_matches,COALESCE(r.average_rating,0) AS average_rating\nFROM matches m JOIN `User` u ON u.user_id=m.user_id\nLEFT JOIN (SELECT reviewed_user_id,AVG(rating) AS average_rating FROM Review GROUP BY reviewed_user_id) r ON r.reviewed_user_id=u.user_id\nLEFT JOIN blocked b ON b.user_id=u.user_id\nWHERE u.status='ACTIVE' AND u.user_id<>%s AND b.user_id IS NULL\nORDER BY (m.offered_matches>0 AND m.wanted_matches>0) DESC,\n(m.offered_matches+m.wanted_matches) DESC,average_rating DESC,u.user_id LIMIT 10\n"

SEARCH_USERS = "SELECT u.user_id,u.username,u.full_name,\n        COALESCE(r.average_rating,0) AS average_rating,\n        COUNT(DISTINCT us.skill_id) AS matching_skills,\n        COUNT(DISTINCT us.skill_id)*COALESCE((SELECT setting_value FROM SystemSetting WHERE setting_key='skill_match_weight'),0.3)\n        +COALESCE(r.average_rating,0)*COALESCE((SELECT setting_value FROM SystemSetting WHERE setting_key='rating_weight'),0.35)\n        +IF(u.last_active_at>=UTC_TIMESTAMP()-INTERVAL 30 DAY,1,0)*COALESCE((SELECT setting_value FROM SystemSetting WHERE setting_key='activity_weight'),0.1) AS score\n        FROM `User` u JOIN UserSkill us ON us.user_id=u.user_id\n        JOIN Skill s ON s.skill_id=us.skill_id\n        LEFT JOIN UserProfile p ON p.user_id=u.user_id\n        LEFT JOIN (SELECT reviewed_user_id,AVG(rating) AS average_rating FROM Review GROUP BY reviewed_user_id) r ON r.reviewed_user_id=u.user_id\n        WHERE u.status='ACTIVE' AND us.is_active=TRUE AND s.is_active=TRUE AND us.skill_type=%s\n        AND (s.skill_name LIKE %s OR s.category LIKE %s OR u.username LIKE %s OR p.bio LIKE %s)\n        AND (%s='' OR s.category=%s) AND (%s='' OR FIELD(us.proficiency,'BEGINNER','INTERMEDIATE','ADVANCED')>=FIELD(%s,'BEGINNER','INTERMEDIATE','ADVANCED'))\n        AND COALESCE(r.average_rating,0)>=%s\n        GROUP BY u.user_id,r.average_rating ORDER BY score DESC,u.user_id LIMIT %s OFFSET %s"

# FR-15: one member's rank among active users; equal scores share a rank.
OWN_RANKING = 'WITH scored AS (' + POPULAR_USERS + '''), ranked AS (
    SELECT scored.*, DENSE_RANK() OVER (ORDER BY score DESC) AS `rank`, COUNT(*) OVER () AS total_active_users
    FROM scored)
SELECT * FROM ranked WHERE user_id=%s'''

# Q-07 (FR-17, FR-18): members with repeated OPEN reports, most urgent first.
MODERATION_PRIORITY = '''SELECT u.user_id,u.username,u.status,
    CAST(SUM(CASE WHEN r.status='OPEN' THEN 1 ELSE 0 END) AS SIGNED) AS open_reports,
    CAST(SUM(CASE WHEN r.status='UNDER_REVIEW' THEN 1 ELSE 0 END) AS SIGNED) AS under_review,
    CAST(SUM(CASE WHEN r.status='RESOLVED' THEN 1 ELSE 0 END) AS SIGNED) AS resolved_before,
    COUNT(DISTINCT CASE WHEN r.status IN ('OPEN','UNDER_REVIEW') THEN c.conversation_id END) AS conversations_to_check,
    GROUP_CONCAT(CASE WHEN r.status='OPEN' THEN r.report_id END ORDER BY r.created_at,r.report_id) AS open_report_ids,
    CAST(MIN(CASE WHEN r.status='OPEN' THEN r.created_at END) AS CHAR) AS oldest_open
FROM Report r
JOIN `User` u ON u.user_id=r.reported_user_id
LEFT JOIN Conversation c ON c.conversation_id=r.conversation_id
GROUP BY u.user_id,u.username,u.status
HAVING open_reports>=%s
ORDER BY open_reports DESC,resolved_before DESC,oldest_open,u.user_id'''

# Q-08 (FR-19): activity per ISO week (Monday to Sunday, UTC), including weeks without activity.
# A member is active in a week if they sent a message, proposed an exchange or sent a report.
WEEKLY_ACTIVITY = '''WITH RECURSIVE weeks AS (
    SELECT UTC_DATE() - INTERVAL WEEKDAY(UTC_DATE()) DAY - INTERVAL %s WEEK AS week_start, 1 AS n
    UNION ALL SELECT week_start + INTERVAL 1 WEEK, n+1 FROM weeks WHERE n<%s
), start AS (
    SELECT MIN(week_start) AS day FROM weeks
), events AS (
    SELECT YEARWEEK(created_at,3) AS iso_week, NULL AS actor, 'USER' AS kind, NULL AS status, COUNT(*) AS total
    FROM `User` WHERE created_at>=(SELECT day FROM start) GROUP BY iso_week
    UNION ALL SELECT YEARWEEK(sent_at,3) AS iso_week, sender_id, 'MESSAGE', NULL, COUNT(*)
    FROM Message WHERE sent_at>=(SELECT day FROM start) GROUP BY iso_week,sender_id
    UNION ALL SELECT YEARWEEK(created_at,3) AS iso_week, requester_id, 'REQUEST', status, COUNT(*)
    FROM ExchangeRequestUsers WHERE created_at>=(SELECT day FROM start) GROUP BY iso_week,requester_id,status
    UNION ALL SELECT YEARWEEK(created_at,3) AS iso_week, reporter_id, 'REPORT', NULL, COUNT(*)
    FROM Report WHERE created_at>=(SELECT day FROM start) GROUP BY iso_week,reporter_id
), totals AS (
    SELECT iso_week, SUM(IF(kind='USER',total,0)) AS registrations,
        COUNT(DISTINCT actor) AS active_users, SUM(IF(kind='MESSAGE',total,0)) AS messages,
        SUM(IF(status='PENDING',total,0)) AS pending, SUM(IF(status='ACCEPTED',total,0)) AS accepted,
        SUM(IF(status='REJECTED',total,0)) AS rejected, SUM(IF(status='COMPLETED',total,0)) AS completed,
        SUM(IF(status='CANCELED',total,0)) AS canceled, SUM(IF(kind='REPORT',total,0)) AS reports
    FROM events GROUP BY iso_week
)
SELECT CAST(w.week_start AS CHAR) AS week_start,
    CAST(COALESCE(t.registrations,0) AS SIGNED) AS registrations, COALESCE(t.active_users,0) AS active_users,
    CAST(COALESCE(t.messages,0) AS SIGNED) AS messages, CAST(COALESCE(t.pending,0) AS SIGNED) AS requests_pending,
    CAST(COALESCE(t.accepted,0) AS SIGNED) AS requests_accepted, CAST(COALESCE(t.rejected,0) AS SIGNED) AS requests_rejected,
    CAST(COALESCE(t.completed,0) AS SIGNED) AS requests_completed, CAST(COALESCE(t.canceled,0) AS SIGNED) AS requests_canceled,
    CAST(COALESCE(t.reports,0) AS SIGNED) AS reports
FROM weeks w LEFT JOIN totals t ON t.iso_week=YEARWEEK(w.week_start,3) ORDER BY w.week_start DESC'''
