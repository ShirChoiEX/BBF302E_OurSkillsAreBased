-- Rafi Putra Abdurrahman: Skill, UserSkill
START TRANSACTION;
INSERT INTO Skill (skill_name, category, description) VALUES ('Academic Writing', 'Communication', 'Essay structure and revision practice.');
SELECT skill_id, skill_name, category FROM Skill WHERE skill_name = 'Academic Writing';
UPDATE UserSkill SET description = 'Available for a one-hour practice session each Saturday.' WHERE user_skill_id = 7 AND user_id = 3;
SELECT user_skill_id, skill_type, description FROM UserSkill WHERE user_id = 3;
DELETE FROM Skill WHERE skill_name = 'Academic Writing';
ROLLBACK;
