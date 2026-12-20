-- Emina Mandzukic: UserProfile, Review
START TRANSACTION;
SELECT user_id, bio FROM UserProfile WHERE user_id = 3;
UPDATE UserProfile SET bio = 'I offer weekly peer learning sessions at the library.' WHERE user_id = 3;
SELECT review_id, rating, comment FROM Review WHERE review_id = 1;
UPDATE Review SET comment = 'Useful exercises and clear explanations.' WHERE review_id = 1;
-- Q-03: completed exchanges of user 3, the skills swapped, and whether user 3 reviewed each one
-- (ExchangeRequestUsers is the view that gives the two users of each request)
SELECT e.request_id, e.completed_at, other.full_name AS partner,
       my_skill.skill_name AS my_skill, their_skill.skill_name AS their_skill,
       r.review_id IS NOT NULL AS reviewed
FROM ExchangeRequestUsers e
JOIN `User` other ON other.user_id = IF(e.requester_id = 3, e.recipient_id, e.requester_id)
JOIN UserSkill mine ON mine.user_skill_id = IF(e.requester_id = 3, e.requester_skill_id, e.recipient_skill_id)
JOIN Skill my_skill ON my_skill.skill_id = mine.skill_id
JOIN UserSkill theirs ON theirs.user_skill_id = IF(e.requester_id = 3, e.recipient_skill_id, e.requester_skill_id)
JOIN Skill their_skill ON their_skill.skill_id = theirs.skill_id
LEFT JOIN Review r ON r.exchange_request_id = e.request_id AND r.reviewer_id = 3
WHERE e.status = 'COMPLETED' AND 3 IN (e.requester_id, e.recipient_id)
ORDER BY e.completed_at DESC;

-- Q-04: public reputation summary of user 3
SELECT u.user_id, u.username, u.full_name, p.bio,
       COUNT(r.review_id) AS review_count,
       ROUND(AVG(r.rating), 1) AS average_rating,
       (SELECT COUNT(*) FROM ExchangeRequestUsers e
         WHERE e.status = 'COMPLETED' AND u.user_id IN (e.requester_id, e.recipient_id)) AS completed
FROM `User` u
JOIN UserProfile p ON p.user_id = u.user_id
LEFT JOIN Review r ON r.reviewed_user_id = u.user_id
WHERE u.user_id = 3 AND u.status = 'ACTIVE'
GROUP BY u.user_id, p.user_id;

SELECT us.skill_type, GROUP_CONCAT(s.skill_name ORDER BY s.skill_name SEPARATOR ', ') AS skills
FROM UserSkill us
JOIN Skill s ON s.skill_id = us.skill_id
WHERE us.user_id = 3 AND us.is_active = TRUE AND s.is_active = TRUE
GROUP BY us.skill_type;

SELECT rating, COUNT(*) AS reviews FROM Review WHERE reviewed_user_id = 3 GROUP BY rating ORDER BY rating DESC;
ROLLBACK;
